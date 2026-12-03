"""
Assignment 7, Problem 1 - object size from CALIBRATED STEREO.

Two views (left = camera 1, right = camera 2) with known intrinsics K1, K2 and
distortion (from the Module 2 checkerboard calibration) and a known relative
pose  P2 = R P1 + t  (from stereo calibration on checkerboard pairs).

Pipeline
--------
1. calibrate_pair   cv2.stereoCalibrate with the intrinsics held fixed -> R, t,
                    E, F. The metric scale of t comes from the square size.
2. triangulate      for each matched pixel pair: undistort to normalised rays,
                    solve the linear (DLT) system with M1 = [I|0], M2 = [R|t]
                    -> P = (X, Y, Z) in the left camera frame. Z is the DEPTH.
3. measure          sizes are Euclidean distances between the 3-D points, so the
                    object need NOT be parallel to the camera:
                      rect     4 corners TL,TR,BR,BL -> width, height
                      circle   >= 5 rim points -> plane fit + circle fit -> diameter
                      polygon  N >= 2 vertices -> every edge length

The same two views may come from two phones held fixed, or from ONE phone moved
sideways while the scene stays still. In the second case the checkerboard pair
must be shot from the exact same two positions as the object pair.
"""

from __future__ import annotations

import cv2
import numpy as np

from .calibration import board_object_points, find_corners
from .measurement import CameraModel

SHAPES = ("rect", "circle", "polygon")


# --------------------------------------------------------------------------- #
# Stereo calibration (extrinsics)
# --------------------------------------------------------------------------- #
def match_corner_order(left: np.ndarray, right: np.ndarray, pattern_size: tuple[int, int]) -> np.ndarray:
    """
    A checkerboard can be reported starting from different corners (and a square
    n x n pattern can also come out rotated by 90 degrees). Pick the ordering of
    the right-image corners whose grid directions agree best with the left image.
    Assumes the two cameras are rolled by less than 45 degrees to each other.
    """
    cols, rows = pattern_size
    g = right.reshape(rows, cols, 2)
    candidates = [g, g[::-1], g[:, ::-1], g[::-1, ::-1]]
    if cols == rows:
        candidates += [c.transpose(1, 0, 2) for c in list(candidates)]

    def axes(grid):
        grid = grid.reshape(rows, cols, 2)
        u = (grid[:, -1] - grid[:, 0]).mean(axis=0)
        v = (grid[-1] - grid[0]).mean(axis=0)
        return u / np.linalg.norm(u), v / np.linalg.norm(v)

    lu, lv = axes(left.reshape(rows, cols, 2))
    best = max(candidates, key=lambda c: float(np.dot(axes(c)[0], lu) + np.dot(axes(c)[1], lv)))
    return best.reshape(-1, 1, 2).astype(np.float32)


def calibrate_pair(
    pairs,
    cam: CameraModel,
    pattern_size: tuple[int, int] = (9, 6),
    square_size_mm: float = 25.0,
) -> dict:
    """
    pairs : list of (name, left_bgr, right_bgr) checkerboard photos.
    cam   : intrinsic calibration (same phone for both views).
    Returns a JSON-serialisable dict with R, t (metres), F, errors and both K's.
    """
    objp = board_object_points(pattern_size, square_size_mm / 1000.0)
    obj, left_pts, right_pts, used, rejected = [], [], [], [], []
    size = cam1 = None

    for name, left, right in pairs:
        h, w = left.shape[:2]
        if right.shape[:2] != (h, w):
            rejected.append(f"{name} (left and right sizes differ)")
            continue
        if size is None:
            size = (w, h)
            cam1, _ = cam.for_image(w, h)
        elif (w, h) != size:
            rejected.append(f"{name} (size {w}x{h} differs from {size[0]}x{size[1]})")
            continue
        cl = find_corners(cv2.cvtColor(left, cv2.COLOR_BGR2GRAY), pattern_size)
        cr = find_corners(cv2.cvtColor(right, cv2.COLOR_BGR2GRAY), pattern_size)
        if cl is None or cr is None:
            rejected.append(f"{name} (board not found in {'left' if cl is None else 'right'} photo)")
            continue
        obj.append(objp)
        left_pts.append(cl)
        right_pts.append(match_corner_order(cl, cr, pattern_size))
        used.append(name)

    if not used:
        raise ValueError(f"No usable checkerboard pair. Check the inner-corner count. Rejected: {rejected}")

    rms, K1, d1, K2, d2, R, T, E, F = cv2.stereoCalibrate(
        obj, left_pts, right_pts, cam1.K.copy(), cam1.dist.copy(), cam1.K.copy(), cam1.dist.copy(), size,
        flags=cv2.CALIB_FIX_INTRINSIC,
        criteria=(cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 200, 1e-9),
    )

    rig = {
        "K1": K1.tolist(), "dist1": d1.ravel().tolist(),
        "K2": K2.tolist(), "dist2": d2.ravel().tolist(),
        "R": R.tolist(), "t": T.ravel().tolist(), "E": E.tolist(), "F": F.tolist(),
        "image_width": size[0], "image_height": size[1],
        "baseline_m": float(np.linalg.norm(T)),
        "rotation_deg": float(np.degrees(np.linalg.norm(cv2.Rodrigues(R)[0]))),
        "rms_px": float(rms),
        "used_pairs": used, "rejected_pairs": rejected,
        "square_size_mm": float(square_size_mm),
        "pattern_size_inner_corners": list(pattern_size),
    }

    # Independent check: triangulate the board corners and compare square edges
    cols = pattern_size[0]
    edges = []
    for cl, cr in zip(left_pts, right_pts):
        P, _ = triangulate(cl.reshape(-1, 2), cr.reshape(-1, 2), rig)
        grid = P.reshape(-1, cols, 3)
        edges.extend(np.linalg.norm(np.diff(grid, axis=1), axis=2).ravel() * 1000)
    rig["check_square_mm_mean"] = float(np.mean(edges))
    rig["check_square_mm_std"] = float(np.std(edges))
    return rig


# --------------------------------------------------------------------------- #
# Triangulation
# --------------------------------------------------------------------------- #
def _arrays(rig: dict):
    return [np.asarray(rig[k], dtype=np.float64) for k in ("K1", "dist1", "K2", "dist2", "R", "t")]


def triangulate(left_px, right_px, rig: dict) -> tuple[np.ndarray, np.ndarray]:
    """
    Matched pixels -> 3-D points (N,3) in the left camera frame (metres), plus
    the reprojection error of each point in pixels (mean of the two views).
    """
    K1, d1, K2, d2, R, t = _arrays(rig)
    pl = np.asarray(left_px, dtype=np.float64).reshape(-1, 1, 2)
    pr = np.asarray(right_px, dtype=np.float64).reshape(-1, 1, 2)
    if len(pl) != len(pr):
        raise ValueError("left and right images need the same number of points")
    n1 = cv2.undistortPoints(pl, K1, d1).reshape(-1, 2)
    n2 = cv2.undistortPoints(pr, K2, d2).reshape(-1, 2)
    M1 = np.hstack([np.eye(3), np.zeros((3, 1))])
    M2 = np.hstack([R, t.reshape(3, 1)])
    X = cv2.triangulatePoints(M1, M2, n1.T, n2.T)
    P = (X[:3] / X[3]).T

    r1 = cv2.projectPoints(P, np.zeros(3), np.zeros(3), K1, d1)[0].reshape(-1, 2)
    r2 = cv2.projectPoints(P, cv2.Rodrigues(R)[0], t, K2, d2)[0].reshape(-1, 2)
    err = (np.linalg.norm(r1 - pl.reshape(-1, 2), axis=1) + np.linalg.norm(r2 - pr.reshape(-1, 2), axis=1)) / 2
    return P, err


def epipolar_curve(left_pt, rig: dict, samples: int = 60) -> list[list[float]]:
    """
    Where the match of a left pixel can lie in the right image: project points of
    the left viewing ray at depths 0.3 m ... 100 m into camera 2 (distortion
    included, so the curve overlays the original photo).
    """
    K1, d1, K2, d2, R, t = _arrays(rig)
    ray = cv2.undistortPoints(np.asarray(left_pt, dtype=np.float64).reshape(1, 1, 2), K1, d1).reshape(2)
    depths = 1.0 / np.linspace(1 / 0.3, 1 / 100.0, samples)
    P = np.column_stack([ray[0] * depths, ray[1] * depths, depths])
    P2 = P @ R.T + t
    P = P[P2[:, 2] > 0.05]
    if len(P) < 2:
        return []
    uv = cv2.projectPoints(P, cv2.Rodrigues(R)[0], t, K2, d2)[0].reshape(-1, 2)
    w, h = rig["image_width"], rig["image_height"]
    # drop points far outside the frame, where the distortion polynomial is meaningless
    keep = (uv[:, 0] > -0.1 * w) & (uv[:, 0] < 1.1 * w) & (uv[:, 1] > -0.1 * h) & (uv[:, 1] < 1.1 * h)
    return uv[keep].tolist()


# --------------------------------------------------------------------------- #
# Shape measurement
# --------------------------------------------------------------------------- #
def fit_circle_3d(P: np.ndarray) -> dict:
    """Least-squares plane through the points, then least-squares circle in it."""
    c = P.mean(axis=0)
    _, _, Vt = np.linalg.svd(P - c)
    e1, e2, n = Vt
    xy = np.column_stack([(P - c) @ e1, (P - c) @ e2])
    # x^2 + y^2 = 2a x + 2b y + k
    A = np.column_stack([2 * xy, np.ones(len(xy))])
    a, b, k = np.linalg.lstsq(A, (xy ** 2).sum(axis=1), rcond=None)[0]
    r = float(np.sqrt(k + a * a + b * b))
    radial = np.linalg.norm(xy - [a, b], axis=1) - r
    return {
        "diameter": 2 * r,
        "center": c + a * e1 + b * e2,
        "normal": n,
        "radial_rms": float(np.sqrt(np.mean(radial ** 2))),
        "plane_rms": float(np.sqrt(np.mean(((P - c) @ n) ** 2))),
    }


def _sizes(P: np.ndarray, shape: str) -> dict[str, float]:
    """Named lengths in metres for one set of 3-D points."""
    d = lambda i, j: float(np.linalg.norm(P[i] - P[j]))
    if shape == "rect":
        return {"width": (d(0, 1) + d(3, 2)) / 2, "height": (d(0, 3) + d(1, 2)) / 2}
    if shape == "circle":
        return {"diameter": fit_circle_3d(P)["diameter"]}
    n = len(P)
    count = 1 if n == 2 else n
    return {f"edge {i + 1}-{(i + 1) % n + 1}": d(i, (i + 1) % n) for i in range(count)}


def measure_stereo(left_px, right_px, rig: dict, shape: str = "rect",
                   sigma_px: float = 2.0, mc_samples: int = 300, seed: int = 0) -> dict:
    """Triangulate the matched points and return depths and dimensions (cm)."""
    if shape not in SHAPES:
        raise ValueError(f"shape must be one of {SHAPES}")
    pl = np.asarray(left_px, dtype=np.float64).reshape(-1, 2)
    pr = np.asarray(right_px, dtype=np.float64).reshape(-1, 2)
    n = len(pl)
    if len(pr) != n:
        raise ValueError("left and right images need the same number of points")
    if shape == "rect" and n != 4:
        raise ValueError("a rectangle needs exactly 4 points per image (TL, TR, BR, BL)")
    if shape == "circle" and n < 5:
        raise ValueError("a circle needs at least 5 rim points per image")
    if shape == "polygon" and n < 2:
        raise ValueError("a polygon needs at least 2 points per image")

    P, err = triangulate(pl, pr, rig)
    if np.any(P[:, 2] <= 0):
        raise ValueError("A point triangulates behind the camera. Check that left/right are not swapped "
                         "and that the points were clicked in the same order in both photos.")
    sizes = _sizes(P, shape)

    # Monte-Carlo: how click noise propagates into each dimension
    rng = np.random.default_rng(seed)
    runs = {k: [] for k in sizes}
    for _ in range(mc_samples):
        Q, _ = triangulate(pl + rng.normal(0, sigma_px, pl.shape), pr + rng.normal(0, sigma_px, pr.shape), rig)
        for k, v in _sizes(Q, shape).items():
            runs[k].append(v)

    out = {
        "shape": shape,
        "points_3d_m": P.tolist(),
        "depths_m": P[:, 2].tolist(),
        "mean_depth_m": float(P[:, 2].mean()),
        "mean_distance_m": float(np.linalg.norm(P, axis=1).mean()),
        "reprojection_error_px": err.tolist(),
        "max_reprojection_error_px": float(err.max()),
        "dimensions": [
            {"name": k, "cm": v * 100, "sigma_cm": float(np.std(runs[k]) * 100)} for k, v in sizes.items()
        ],
    }
    if shape == "circle":
        fit = fit_circle_3d(P)
        out["circle"] = {
            "center_m": fit["center"].tolist(),
            "radial_rms_cm": fit["radial_rms"] * 100,
            "plane_rms_cm": fit["plane_rms"] * 100,
        }
    return out
