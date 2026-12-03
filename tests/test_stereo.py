"""
README - tests/test_stereo.py
=============================
Self-test of the calibrated-stereo code on SYNTHETIC data with a known rig:
checkerboard pairs are rendered, the stereo calibration is recovered through the
web API, and objects of known size (tilted rectangle, circle, pentagon) at
about 2.5 m are measured.

Run (from the repo root):
    python tests/test_stereo.py                   # exit code 0 = pass
    python tests/test_stereo.py --save-images DIR # also write the test photos

The synthetic images are for testing only; they are not assignment data.
"""

from __future__ import annotations

import argparse
import io
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from webapp import module7  # noqa: E402
from webapp.app import app  # noqa: E402
import webapp.module2 as module2  # noqa: E402

W, H = 1600, 1200
K = np.array([[1300.0, 0, 800.0], [0, 1300.0, 600.0], [0, 0, 1]])
R = cv2.Rodrigues(np.array([0.01, -0.06, 0.005]))[0]
T = np.array([-0.20, 0.004, 0.006])  # 20 cm baseline
PATTERN, SQUARE = (9, 6), 0.04       # 40 mm squares


def project(P, right: bool) -> np.ndarray:
    P = np.asarray(P, float)
    if right:
        P = P @ R.T + T
    uv = P @ K.T
    return uv[:, :2] / uv[:, 2:]


def render_board(rvec, tvec, right: bool) -> np.ndarray:
    """Warp a flat checkerboard texture into a camera view (no lens distortion)."""
    cols, rows = PATTERN[0] + 1, PATTERN[1] + 1
    cell = 100
    tex = np.full(((rows + 2) * cell, (cols + 2) * cell), 255, np.uint8)
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                tex[(r + 1) * cell:(r + 2) * cell, (c + 1) * cell:(c + 2) * cell] = 0
    th, tw = tex.shape
    corners_tex = np.float32([[0, 0], [tw, 0], [tw, th], [0, th]])
    plane = np.column_stack([(corners_tex / cell - 1) * SQUARE, np.zeros(4)])
    plane -= [cols * SQUARE / 2, rows * SQUARE / 2, 0]
    P = plane @ cv2.Rodrigues(np.asarray(rvec, float))[0].T + tvec
    Hm = cv2.getPerspectiveTransform(corners_tex, np.float32(project(P, right)))
    img = cv2.warpPerspective(tex, Hm, (W, H), flags=cv2.INTER_LINEAR, borderValue=180)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)


def png(img) -> io.BytesIO:
    return io.BytesIO(cv2.imencode(".png", img)[1].tobytes())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save-images", type=Path)
    a = ap.parse_args()

    # keep the real app state untouched
    tmp = Path(tempfile.mkdtemp())
    module2.CALIB_FILE = tmp / "calibration.json"
    module2.UPLOADS = module7.UPLOADS = tmp
    module7.RIG_FILE = tmp / "stereo.json"
    client = app.test_client()
    client.post("/module2/api/calibration", json={
        "camera_matrix": K.tolist(), "dist_coeffs": [0, 0, 0, 0, 0], "image_width": W, "image_height": H})

    poses = [([0.0, 0.0, 0.0], [0.05, 0.0, 1.3]), ([0.35, -0.2, 0.05], [-0.1, 0.05, 1.5]),
             ([-0.25, 0.35, -0.1], [0.2, -0.1, 1.6])]
    boards = [(render_board(r, t, False), render_board(r, t, True)) for r, t in poses]
    if a.save_images:
        a.save_images.mkdir(parents=True, exist_ok=True)
        for i, (l, r) in enumerate(boards):
            cv2.imwrite(str(a.save_images / f"board_left{i}.png"), l)
            cv2.imwrite(str(a.save_images / f"board_right{i}.png"), r)

    res = client.post("/module7/api/calibrate", content_type="multipart/form-data", data={
        "left": [(png(l), f"left{i}.png") for i, (l, _) in enumerate(boards)],
        "right": [(png(r), f"right{i}.png") for i, (_, r) in enumerate(boards)],
        "cols": "9", "rows": "6", "square_mm": "40"})
    rig = res.get_json()
    assert res.status_code == 200, rig
    rig = rig["rig"]
    ok = True

    def check(label, got, want, tol_pct):
        nonlocal ok
        err = (got - want) / want * 100
        good = abs(err) <= tol_pct
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {label:<22} {got:9.3f}  true {want:9.3f}  ({err:+.2f} %)")

    print(f"stereo calibration: {len(rig['used_pairs'])} pairs, RMS {rig['rms_px']:.3f} px")
    check("baseline (cm)", rig["baseline_m"] * 100, float(np.linalg.norm(T)) * 100, 1.0)
    check("square (mm)", rig["check_square_mm_mean"], 40.0, 1.0)

    ids = []
    for name in ("l.png", "r.png"):
        up = client.post("/module2/api/image", content_type="multipart/form-data",
                         data={"image": (png(np.zeros((H, W, 3), np.uint8)), name)})
        ids.append(up.get_json()["id"])

    # objects tilted about the vertical axis, centred near 2.5 m
    tilt = cv2.Rodrigues(np.array([0.0, 0.5, 0.0]))[0]
    place = lambda xy: np.column_stack([xy, np.zeros(len(xy))]) @ tilt.T + [0.05, 0.02, 2.5]
    angles = np.linspace(0, 2 * np.pi, 8, endpoint=False)
    pent = 0.3 * np.column_stack([np.cos(angles[:5] * 8 / 5), np.sin(angles[:5] * 8 / 5)])
    cases = {
        "rect": (place(np.array([[-.3, -.2], [.3, -.2], [.3, .2], [-.3, .2]])), [60.0, 40.0]),
        "circle": (place(0.25 * np.column_stack([np.cos(angles), np.sin(angles)])), [50.0]),
        "polygon": (place(pent), [np.linalg.norm(pent[(i + 1) % 5] - pent[i]) * 100 for i in range(5)]),
    }
    for shape, (P, truth) in cases.items():
        body = {"left_id": ids[0], "right_id": ids[1], "shape": shape, "sigma_px": 0.5,
                "left": project(P, False).tolist(), "right": project(P, True).tolist()}
        res = client.post("/module7/api/measure", json=body)
        out = res.get_json()
        assert res.status_code == 200, out
        print(f"{shape}: mean depth {out['mean_depth_m']:.3f} m")
        check("depth Z (m)", out["mean_depth_m"], float(P[:, 2].mean()), 1.5)
        for d, want in zip(out["dimensions"], truth):
            check(d["name"] + " (cm)", d["cm"], want, 1.5)

    eg = client.post("/module7/api/epipolar", json={"left_id": ids[0], "right_id": ids[1], "points": [[800, 600]]})
    assert eg.status_code == 200 and len(eg.get_json()["curves"][0]) > 5
    assert client.get("/module7/").status_code == 200

    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
