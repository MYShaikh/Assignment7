"""
Assignment 7, Problem 3 - room dimensions from videos with a stereo setup.

A room is static, so the two stereo views do not have to be taken at the same
instant: they can come from two phones, from two videos of one phone, or from
two moments of ONE video in which the phone is moved sideways.

Pipeline
--------
1. calibrate_from_video  intrinsics from a checkerboard video. Video mode crops
                         and rescales the sensor, so the PHOTO calibration of
                         Module 2 must not be used for video frames.
2. grab_frame            sharpest frame near a chosen time.
3. relative pose of the two views, either
     pose_from_scene     SIFT matches -> essential matrix -> R, t direction;
                         the length of t is the tape-measured camera shift, or
     stereo.calibrate_pair   from a checkerboard seen in both frames.
4. stereo.triangulate    clicked room corners -> 3-D -> wall width / height.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from . import calibration, stereo
from .measurement import CameraModel


# --------------------------------------------------------------------------- #
# Video access
# --------------------------------------------------------------------------- #
def _open(path) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("Could not open that video file.")
    return cap


def video_info(path) -> dict:
    cap = _open(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    ok, frame = cap.read()  # use a decoded frame: it has the rotation applied
    cap.release()
    if not ok or n < 1:
        raise ValueError("The video has no readable frames.")
    return {"fps": float(fps), "frames": n, "duration_s": n / fps,
            "width": frame.shape[1], "height": frame.shape[0]}


def sharpness(img: np.ndarray) -> float:
    """Variance of the Laplacian: larger means less motion blur."""
    return float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())


def grab_frame(path, time_s: float, window_s: float = 0.15) -> np.ndarray:
    """Return the sharpest frame within +/- window_s of time_s."""
    info = video_info(path)
    last = info["frames"] - 1
    centre = int(np.clip(round(time_s * info["fps"]), 0, last))
    half = int(round(window_s * info["fps"]))
    cap = _open(path)
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, centre - half))
    best, best_score = None, -1.0
    for _ in range(2 * half + 1):
        ok, frame = cap.read()
        if not ok:
            break
        score = sharpness(frame)
        if score > best_score:
            best, best_score = frame, score
    cap.release()
    if best is None:
        raise ValueError(f"No frame at {time_s:.2f} s.")
    return best


# --------------------------------------------------------------------------- #
# Intrinsics from a checkerboard video
# --------------------------------------------------------------------------- #
def calibrate_from_video(path, pattern_size=(9, 6), square_size_mm=25.0, max_views: int = 25) -> dict:
    """Sample frames evenly (sharpest of each time slot) and calibrate."""
    info = video_info(path)
    step = info["duration_s"] / max_views

    def frames():
        for i in range(max_views):
            t = (i + 0.5) * step
            yield f"t={t:.1f}s", grab_frame(path, t, min(0.15, step / 2))

    result, _ = calibration.calibrate(frames(), tuple(pattern_size), square_size_mm)
    d = result.to_dict()
    d["source"] = "checkerboard video"
    return d


# --------------------------------------------------------------------------- #
# Relative pose from the room itself
# --------------------------------------------------------------------------- #
def _skew(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def refine_pose(R, t, n1, n2, scale: float, iterations: int = 30):
    """
    Levenberg-Marquardt on all inliers. RANSAC returns the model of one small
    sample; here R and the direction of t (5 parameters) are re-fitted by
    minimising the Sampson (first-order geometric) error, with Huber weights.

    n1, n2 : normalised image points (N,2). scale : focal length in pixels, so
    that residuals are in pixels.
    """
    x1 = np.column_stack([n1, np.ones(len(n1))])
    x2 = np.column_stack([n2, np.ones(len(n2))])
    t = t / np.linalg.norm(t)

    def apply(R0, t0, d):
        basis = np.linalg.svd(t0.reshape(1, 3))[2][1:]  # two directions normal to t
        t_new = t0 + d[3:] @ basis
        return cv2.Rodrigues(d[:3])[0] @ R0, t_new / np.linalg.norm(t_new)

    def residuals(R0, t0):
        E = _skew(t0) @ R0
        l2, l1 = x1 @ E.T, x2 @ E
        num = (x2 * l2).sum(axis=1)
        return scale * num / np.sqrt((l2[:, :2] ** 2).sum(axis=1) + (l1[:, :2] ** 2).sum(axis=1))

    def cost(r, huber=1.0):
        a = np.abs(r)
        return np.where(a <= huber, 0.5 * a * a, huber * (a - 0.5 * huber)).sum()

    lam = 1e-3
    for _ in range(iterations):
        r = residuals(R, t)
        J = np.column_stack([(residuals(*apply(R, t, e)) - r) / 1e-6 for e in np.eye(5) * 1e-6])
        w = np.minimum(1.0, 1.0 / np.maximum(np.abs(r), 1e-12))
        A, g = J.T @ (J * w[:, None]), J.T @ (w * r)
        step = -np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), g)
        R_new, t_new = apply(R, t, step)
        if cost(residuals(R_new, t_new)) < cost(r):
            R, t, lam = R_new, t_new, lam / 10
            if np.linalg.norm(step) < 1e-10:
                break
        else:
            lam *= 10
    return R, t


def translation_only_pose(n1, n2, scale: float, threshold_px: float = 1.5, trials: int = 3000):
    """
    Direction of t when the camera did NOT turn between the views (R = I).

    The epipolar constraint x2 . (t x x1) = 0 becomes t . (x1 x x2) = 0, so only
    2 unknowns remain. This avoids the confusion between a small turn and a
    sideways shift when most matched features are far away. If the camera did
    turn, the result is biased: check it against one tape-measured length.

    n1, n2 : normalised image points (N,2). scale : focal length in pixels.
    Returns (unit t, boolean inlier mask).
    """
    x1 = np.column_stack([n1, np.ones(len(n1))])
    x2 = np.column_stack([n2, np.ones(len(n2))])
    A = np.cross(x1, x2)

    def residuals(t):  # signed distance of x2 from its epipolar line, pixels
        lines = np.cross(t, x1)
        return scale * (x2 * lines).sum(axis=1) / np.maximum(np.linalg.norm(lines[:, :2], axis=1), 1e-12)

    rng = np.random.default_rng(0)
    best, best_cost = None, np.inf
    for _ in range(trials):  # RANSAC (truncated squared cost), 2 points per sample
        i, j = rng.choice(len(x1), 2, replace=False)
        t = np.cross(A[i], A[j])
        norm = np.linalg.norm(t)
        if norm < 1e-12:
            continue
        cost = np.minimum(residuals(t / norm) ** 2, threshold_px ** 2).sum()
        if cost < best_cost:
            best, best_cost = t / norm, cost
    if best is None:
        raise ValueError("Could not estimate the camera motion from these frames.")
    t = best
    for _ in range(8):  # least squares on the inliers
        keep = np.abs(residuals(t)) < threshold_px
        t = np.linalg.svd(A[keep] / np.linalg.norm(x1[keep], axis=1)[:, None])[2][-1]

    # sign: the points must be in front of both cameras (x2 z2 = x1 z1 + t)
    front = 0
    for a, b in zip(x1[keep], x2[keep]):
        z = np.linalg.lstsq(np.column_stack([-a, b]), t, rcond=None)[0]
        front += 1 if (z > 0).all() else -1
    return (t if front >= 0 else -t), keep


def pose_from_scene(left: np.ndarray, right: np.ndarray, cam: CameraModel, baseline_m: float,
                    no_turn: bool = False) -> dict:
    """
    Estimate the pose of the second view from natural features.

    baseline_m : distance between the two camera positions (tape measure). The
    essential matrix gives only the DIRECTION of t, so this sets the scale and
    every measured length is proportional to it.
    no_turn : assume the camera was slid without rotating (see
    translation_only_pose).
    Returns a rig dict compatible with cvcore.stereo.
    """
    if left.shape[:2] != right.shape[:2]:
        raise ValueError("Both frames must have the same resolution and orientation.")
    if baseline_m <= 0:
        raise ValueError("Enter the distance between the two camera positions.")
    h, w = left.shape[:2]
    cam, _ = cam.for_image(w, h)

    sift = cv2.SIFT_create(nfeatures=6000, contrastThreshold=0.01)
    k1, d1 = sift.detectAndCompute(cv2.cvtColor(left, cv2.COLOR_BGR2GRAY), None)
    k2, d2 = sift.detectAndCompute(cv2.cvtColor(right, cv2.COLOR_BGR2GRAY), None)
    if d1 is None or d2 is None or len(k1) < 20 or len(k2) < 20:
        raise ValueError("Too few features. Include textured things (posters, furniture) in view.")
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    back = {m.queryIdx: m.trainIdx for m in matcher.match(d2, d1)}
    good = [m for m, n in matcher.knnMatch(d1, d2, k=2)
            if m.distance < 0.75 * n.distance and back.get(m.trainIdx) == m.queryIdx]
    if len(good) < 20:
        raise ValueError(f"Only {len(good)} feature matches. The two views must overlap and have texture.")
    p1 = np.float64([k1[m.queryIdx].pt for m in good])
    p2 = np.float64([k2[m.trainIdx].pt for m in good])

    n1 = cv2.undistortPoints(p1.reshape(-1, 1, 2), cam.K, cam.dist).reshape(-1, 2)
    n2 = cv2.undistortPoints(p2.reshape(-1, 1, 2), cam.K, cam.dist).reshape(-1, 2)
    if no_turn:
        R = np.eye(3)
        t, keep = translation_only_pose(n1, n2, cam.f_mean)
        if keep.sum() < 15:
            raise ValueError("Too few matches fit a straight slide. Did the camera turn?")
    else:
        cv2.setRNGSeed(0)
        E, mask = cv2.findEssentialMat(n1, n2, np.eye(3), method=cv2.RANSAC, prob=0.9999,
                                       threshold=1.0 / cam.f_mean)
        if E is None or E.shape != (3, 3):
            raise ValueError("Could not estimate the camera motion from these frames.")
        inliers, R, t, mask = cv2.recoverPose(E, n1, n2, np.eye(3), mask=mask)
        keep = mask.ravel() > 0
        if inliers < 15:
            raise ValueError("The camera motion is not consistent. Move sideways and keep the scene still.")
        R, t = refine_pose(R, t.ravel(), n1[keep], n2[keep], cam.f_mean)
    t = t * baseline_m
    E = _skew(t / baseline_m) @ R

    Ki = np.linalg.inv(cam.K)
    rig = {
        "K1": cam.K.tolist(), "dist1": cam.dist.tolist(),
        "K2": cam.K.tolist(), "dist2": cam.dist.tolist(),
        "R": R.tolist(), "t": t.tolist(), "E": E.tolist(), "F": (Ki.T @ E @ Ki).tolist(),
        "image_width": w, "image_height": h,
        "baseline_m": float(baseline_m),
        "rotation_deg": float(np.degrees(np.linalg.norm(cv2.Rodrigues(R)[0]))),
        "method": "scene features",
        "no_turn": bool(no_turn),
    }
    P, err = stereo.triangulate(p1[keep], p2[keep], rig)
    rays1 = P / np.linalg.norm(P, axis=1, keepdims=True)
    C2 = -R.T @ t
    rays2 = (P - C2) / np.linalg.norm(P - C2, axis=1, keepdims=True)
    parallax = np.degrees(np.arccos(np.clip((rays1 * rays2).sum(axis=1), -1, 1)))
    rig.update({
        "matches": len(good), "inliers": int(keep.sum()),
        "rms_px": float(math.sqrt(np.mean(err ** 2))),
        "median_parallax_deg": float(np.median(parallax)),
    })
    warnings = []
    if rig["median_parallax_deg"] < 1.5:
        warnings.append("Very little parallax: move the camera farther sideways.")
    if abs(C2[0]) < 0.8 * baseline_m:
        warnings.append("The motion was not mainly sideways, which weakens depth accuracy.")
    if keep.sum() < 60:
        warnings.append("Few inlier matches: add textured objects to the view.")
    if no_turn:
        warnings.append("Assumes the phone did not turn. Check one length against a tape measure.")
    rig["warnings"] = warnings
    return rig
