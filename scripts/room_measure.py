"""
README - scripts/room_measure.py   (Assignment 7, Problem 3)
============================================================
Command-line version of the room measurement from videos.

Step A: calibrate the VIDEO camera from a checkerboard video

    python scripts/room_measure.py calibrate board.mp4 --cols 9 --rows 6 --square-mm 25

Step B: save the two frames of one wall (right video defaults to the left one)

    python scripts/room_measure.py frames wall.mp4 --t-left 1.0 --t-right 5.0

    Open data/stereo/left.png and right.png in an image viewer that shows pixel
    coordinates and note the two end points of the dimension in each.

Step C: measure (--baseline-cm = tape-measured camera shift)

    python scripts/room_measure.py measure --baseline-cm 30 \
        --left-points "210,640 1700,655" --right-points "90,640 1560,655"

The web app (/module7/room) does the same with clicking instead of typing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cvcore import measurement, room, stereo  # noqa: E402
from cvcore.imageio import load_image  # noqa: E402

OUT = ROOT / "data" / "stereo"


def points(text):
    return [[float(v) for v in pair.split(",")] for pair in text.split()]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("calibrate")
    c.add_argument("video")
    c.add_argument("--cols", type=int, default=9)
    c.add_argument("--rows", type=int, default=6)
    c.add_argument("--square-mm", type=float, default=25.0)

    f = sub.add_parser("frames")
    f.add_argument("video")
    f.add_argument("--right-video")
    f.add_argument("--t-left", type=float, required=True)
    f.add_argument("--t-right", type=float, required=True)

    m = sub.add_parser("measure")
    m.add_argument("--baseline-cm", type=float, required=True)
    m.add_argument("--left-points", required=True)
    m.add_argument("--right-points", required=True)
    m.add_argument("--no-turn", action="store_true", help="the camera was slid without rotating")

    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    calib_file = OUT / "video_calibration.json"
    if a.cmd == "calibrate":
        d = room.calibrate_from_video(a.video, (a.cols, a.rows), a.square_mm)
        calib_file.write_text(json.dumps(d, indent=2))
        print(f"{len(d['used_images'])} frames used, fx {d['fx']:.1f} fy {d['fy']:.1f}, "
              f"RMS {d['rms_reprojection_error_px']:.3f} px -> {calib_file}")
    elif a.cmd == "frames":
        cv2.imwrite(str(OUT / "left.png"), room.grab_frame(a.video, a.t_left))
        cv2.imwrite(str(OUT / "right.png"), room.grab_frame(a.right_video or a.video, a.t_right))
        print(f"saved {OUT / 'left.png'} and {OUT / 'right.png'}")
    else:
        cam = measurement.CameraModel.from_dict(json.loads(calib_file.read_text()))
        rig = room.pose_from_scene(load_image(OUT / "left.png"), load_image(OUT / "right.png"),
                                   cam, a.baseline_cm / 100, a.no_turn)
        for w in rig["warnings"]:
            print("warning:", w)
        r = stereo.measure_stereo(points(a.left_points), points(a.right_points), rig, "polygon")
        print(f"pose: {rig['inliers']} matches, RMS {rig['rms_px']:.2f} px, parallax {rig['median_parallax_deg']:.1f} deg")
        for d in r["dimensions"]:
            print(f"{d['name']}: {d['cm']:.1f} cm +/- {d['sigma_cm']:.1f}  (depths "
                  + ", ".join(f"{z:.2f} m" for z in r["depths_m"]) + ")")


if __name__ == "__main__":
    main()
