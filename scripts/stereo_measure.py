"""
README - scripts/stereo_measure.py   (Assignment 7, Problem 1)
==============================================================
Command-line version of the calibrated-stereo measurement.

Step A: stereo calibration from checkerboard photos (needs data/calibration.json,
        the intrinsic calibration of the phone from Module 2)

    python scripts/stereo_measure.py calibrate \
        --left data/stereo/calib/left*.jpg --right data/stereo/calib/right*.jpg \
        --cols 9 --rows 6 --square-mm 25 --out data/stereo.json

Step B: measure with matched pixel points "x,y x,y ..." (same order in both)

    python scripts/stereo_measure.py measure --rig data/stereo.json --shape rect \
        --left-points  "100,200 500,200 500,600 100,600" \
        --right-points "60,200 455,200 455,600 60,600"

    --shape rect (4 points: TL TR BR BL), circle (>= 5 rim points),
    polygon (>= 2 vertices). The web app (/module7) lets you click the points.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cvcore import measurement, stereo  # noqa: E402
from cvcore.imageio import load_image  # noqa: E402


def expand(patterns):
    """Windows shells do not expand wildcards, so do it here."""
    return sorted(p for pat in patterns for p in (glob.glob(pat) or [pat]))


def points(text):
    return [[float(v) for v in pair.split(",")] for pair in text.split()]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("calibrate")
    c.add_argument("--left", nargs="+", required=True)
    c.add_argument("--right", nargs="+", required=True)
    c.add_argument("--intrinsics", default=str(ROOT / "data" / "calibration.json"))
    c.add_argument("--cols", type=int, default=9)
    c.add_argument("--rows", type=int, default=6)
    c.add_argument("--square-mm", type=float, default=25.0)
    c.add_argument("--out", default=str(ROOT / "data" / "stereo.json"))

    m = sub.add_parser("measure")
    m.add_argument("--rig", default=str(ROOT / "data" / "stereo.json"))
    m.add_argument("--shape", choices=stereo.SHAPES, default="rect")
    m.add_argument("--left-points", required=True)
    m.add_argument("--right-points", required=True)

    a = ap.parse_args()
    if a.cmd == "calibrate":
        left, right = expand(a.left), expand(a.right)
        if len(left) != len(right):
            ap.error(f"{len(left)} left photos but {len(right)} right photos")
        cam = measurement.CameraModel.from_dict(json.loads(Path(a.intrinsics).read_text()))
        pairs = ((f"{Path(x).name} | {Path(y).name}", load_image(x), load_image(y)) for x, y in zip(left, right))
        rig = stereo.calibrate_pair(pairs, cam, (a.cols, a.rows), a.square_mm)
        Path(a.out).write_text(json.dumps(rig, indent=2))
        print(f"pairs used {len(rig['used_pairs'])}, rejected {rig['rejected_pairs']}")
        print(f"baseline {rig['baseline_m'] * 100:.2f} cm, rotation {rig['rotation_deg']:.2f} deg, "
              f"RMS {rig['rms_px']:.3f} px")
        print(f"triangulated square {rig['check_square_mm_mean']:.2f} mm (true {a.square_mm}) -> {a.out}")
    else:
        rig = json.loads(Path(a.rig).read_text())
        r = stereo.measure_stereo(points(a.left_points), points(a.right_points), rig, a.shape)
        print(f"mean depth Z = {r['mean_depth_m']:.3f} m, max reprojection error "
              f"{r['max_reprojection_error_px']:.2f} px")
        for d in r["dimensions"]:
            print(f"  {d['name']:<10} {d['cm']:8.2f} cm  +/- {d['sigma_cm']:.2f}")


if __name__ == "__main__":
    main()
