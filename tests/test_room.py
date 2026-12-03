"""
README - tests/test_room.py
===========================
Self-test of the room measurement on SYNTHETIC videos. A textured box room
(4.0 m wide, 2.6 m high, far wall 4.0 m away) is rendered from two positions
30 cm apart, plus a checkerboard video for calibration. The whole web API is
exercised: video calibration, frame grab, pose from the scene, measurement.

Run (from the repo root):
    python tests/test_room.py                   # exit code 0 = pass
    python tests/test_room.py --save-videos DIR # also keep the test videos

The synthetic videos are for testing only; they are not assignment data.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cvcore import room  # noqa: E402
from webapp import module7_room  # noqa: E402
from webapp.app import app  # noqa: E402
import webapp.module2 as module2  # noqa: E402

W, H = 1920, 1080
K = np.array([[1400.0, 0, 960.0], [0, 1400.0, 540.0], [0, 0, 1]])
R2 = cv2.Rodrigues(np.array([0.005, -0.02, 0.003]))[0]
C2 = np.array([0.30, 0.005, 0.0])            # second camera centre (30 cm to the right)
X0, X1, Y0, Y1, Z0, Z1 = -2.0, 2.0, -1.2, 1.4, 1.0, 4.0


def project(P, second: bool) -> np.ndarray:
    P = np.asarray(P, float)
    if second:
        P = (P - C2) @ R2.T
    uv = P @ K.T
    return uv[:, :2] / uv[:, 2:]


def texture(seed: int) -> np.ndarray:
    """Random shapes: plenty of distinctive corners for SIFT."""
    rng = np.random.default_rng(seed)
    img = np.full((900, 1200, 3), 170, np.uint8)
    for _ in range(900):
        x, y = int(rng.integers(0, 1200)), int(rng.integers(0, 900))
        color = tuple(int(v) for v in rng.integers(0, 255, 3))
        if rng.random() < 0.5:
            cv2.circle(img, (x, y), int(rng.integers(4, 28)), color, -1)
        else:
            cv2.rectangle(img, (x, y), (x + int(rng.integers(6, 50)), y + int(rng.integers(6, 50))), color, -1)
    return img


def warp_quad(canvas, tex, corners3d, second):
    th, tw = tex.shape[:2]
    src = np.float32([[0, 0], [tw, 0], [tw, th], [0, th]])
    Hm = cv2.getPerspectiveTransform(src, np.float32(project(corners3d, second)))
    warped = cv2.warpPerspective(tex, Hm, (W, H))
    mask = cv2.warpPerspective(np.full((th, tw), 255, np.uint8), Hm, (W, H), flags=cv2.INTER_NEAREST)
    canvas[mask > 0] = warped[mask > 0]


def render_room(second: bool) -> np.ndarray:
    quads = [
        [(X0, Y0, Z1), (X1, Y0, Z1), (X1, Y1, Z1), (X0, Y1, Z1)],  # far wall
        [(X0, Y1, Z1), (X1, Y1, Z1), (X1, Y1, Z0), (X0, Y1, Z0)],  # floor
        [(X0, Y0, Z0), (X1, Y0, Z0), (X1, Y0, Z1), (X0, Y0, Z1)],  # ceiling
        [(X0, Y0, Z0), (X0, Y0, Z1), (X0, Y1, Z1), (X0, Y1, Z0)],  # left wall
        [(X1, Y0, Z1), (X1, Y0, Z0), (X1, Y1, Z0), (X1, Y1, Z1)],  # right wall
    ]
    img = np.zeros((H, W, 3), np.uint8)
    for i, q in enumerate(quads):
        warp_quad(img, texture(i + 1), q, second)
    return img


def render_board(rvec, tvec) -> np.ndarray:
    cols, rows, sq, cell = 10, 7, 0.06, 80
    tex = np.full(((rows + 2) * cell, (cols + 2) * cell, 3), 255, np.uint8)
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                tex[(r + 1) * cell:(r + 2) * cell, (c + 1) * cell:(c + 2) * cell] = 0
    plane = np.array([[-1, -1, 0], [cols + 1, -1, 0], [cols + 1, rows + 1, 0], [-1, rows + 1, 0]], float) * sq
    plane -= [cols * sq / 2, rows * sq / 2, 0]
    img = np.full((H, W, 3), 120, np.uint8)
    warp_quad(img, tex, plane @ cv2.Rodrigues(np.asarray(rvec, float))[0].T + tvec, False)
    return img


def write_video(path: Path, stills, repeat: int):
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (W, H))
    assert out.isOpened(), "OpenCV cannot write mp4 on this machine"
    for img in stills:
        for _ in range(repeat):
            out.write(img)
    out.release()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save-videos", type=Path)
    a = ap.parse_args()

    tmp = Path(tempfile.mkdtemp())
    out = a.save_videos or tmp
    out.mkdir(parents=True, exist_ok=True)
    # keep the real app state untouched
    module2.UPLOADS = module7_room.UPLOADS = tmp
    module7_room.VIDEOS = tmp
    module7_room.CALIB_FILE = tmp / "video_calibration.json"
    client = app.test_client()

    rng = np.random.default_rng(3)
    boards = [render_board(rng.uniform(-0.45, 0.45, 3) * [1, 1, 0.4],
                           [rng.uniform(-0.55, 0.55), rng.uniform(-0.28, 0.28), rng.uniform(1.1, 1.8)])
              for _ in range(50)]  # spread into the frame corners
    write_video(out / "board.mp4", boards, 2)
    write_video(out / "wall.mp4", [render_room(False), render_room(True)], 20)  # 0-2 s left, 2-4 s right

    def post(url, **kw):
        res = client.post("/module7/room/api/" + url, **kw)
        body = res.get_json()
        assert res.status_code == 200, (url, body)
        return body

    def upload(name):
        with open(out / name, "rb") as fh:
            return post("video", data={"video": (fh, name)}, content_type="multipart/form-data")

    ok = True

    def check(label, got, want, tol_pct):
        nonlocal ok
        err = (got - want) / want * 100
        good = abs(err) <= tol_pct
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {label:<24} {got:9.2f}  true {want:9.2f}  ({err:+.2f} %)")

    cal = post("calibrate", json={"video_id": upload("board.mp4")["id"], "cols": 9, "rows": 6, "square_mm": 60})["calibration"]
    print(f"video calibration: {len(cal['used_images'])} frames, RMS {cal['rms_reprojection_error_px']:.3f} px")
    check("fx (px)", cal["fx"], K[0, 0], 1.5)

    vid = upload("wall.mp4")["id"]
    left = post("frame", json={"video_id": vid, "time_s": 1.0})["id"]
    right = post("frame", json={"video_id": vid, "time_s": 3.0})["id"]
    rig = post("pose", json={"method": "scene", "left_id": left, "right_id": right,
                             "baseline_m": float(np.linalg.norm(C2))})["rig"]
    print(f"pose: {rig['inliers']}/{rig['matches']} matches, RMS {rig['rms_px']:.3f} px, "
          f"parallax {rig['median_parallax_deg']:.1f} deg")

    dims = {
        "wall width (cm)": ([(X0, Y1, Z1), (X1, Y1, Z1)], (X1 - X0) * 100),
        "room height (cm)": ([(X0, Y0, Z1), (X0, Y1, Z1)], (Y1 - Y0) * 100),
        "floor edge depth (cm)": ([(X0, Y1, Z1), (X0, Y1, 3.7)], (Z1 - 3.7) * 100),  # both ends in frame
    }
    for label, (P, truth) in dims.items():
        r = post("measure", json={"rig": rig, "left": project(P, False).tolist(), "right": project(P, True).tolist()})
        check(label, r["dimensions"][0]["cm"], truth, 3.0)

    curves = post("epipolar", json={"rig": rig, "points": [[960, 540]]})["curves"]
    assert len(curves[0]) > 5
    assert client.get("/module7/room/").status_code == 200

    # "no turning" option: pure sideways slide, noisy points with some wrong matches
    X = rng.uniform([-2, -1, 3], [2, 1, 5], (80, 3))
    shift = np.array([0.6, -0.05, -0.04])
    n1 = X[:, :2] / X[:, 2:] + rng.normal(0, 0.3 / 750, (80, 2))
    n2 = (X + shift)[:, :2] / (X + shift)[:, 2:] + rng.normal(0, 0.3 / 750, (80, 2))
    n2[:15] += rng.uniform(-0.1, 0.1, (15, 2))
    t, _ = room.translation_only_pose(n1, n2, 750.0)
    angle = np.degrees(np.arccos(np.clip(t @ shift / np.linalg.norm(shift), -1, 1)))
    good = bool(angle < 2.0)
    ok &= good
    print(f"  {'ok  ' if good else 'FAIL'} no-turn direction error {angle:.2f} deg")

    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
