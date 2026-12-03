"""
README - webapp/module7.py   (Assignment 7, Problem 1: calibrated stereo)
=========================================================================
Flask blueprint mounted at /module7 by webapp/app.py.

Run (from the repo root):
    pip install -r requirements.txt
    python -m webapp.app          # then open http://127.0.0.1:5000/module7/

It reuses the intrinsic calibration held by the Module 2 page (seeded from
data/calibration.json) and stores the stereo rig in data/webapp_state/stereo.json.
All computer-vision work is in cvcore/stereo.py.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from flask import Blueprint, abort, jsonify, render_template, request, send_file

from cvcore import measurement, stereo
from cvcore.imageio import load_image

from .module2 import ROOT, STATE, UPLOADS, _get_calib

RIG_FILE = STATE / "stereo.json"
SAMPLE_RIG = ROOT / "data" / "stereo_rig.json"  # calibration of the keychain photos in media/
if not RIG_FILE.exists() and SAMPLE_RIG.exists():  # fresh server: start with the sample
    shutil.copyfile(SAMPLE_RIG, RIG_FILE)
bp = Blueprint("module7", __name__, template_folder="templates")


def _err(msg: str, code: int = 400):
    return jsonify({"error": msg}), code


def _get_rig() -> dict | None:
    return json.loads(RIG_FILE.read_text()) if RIG_FILE.exists() else None


@bp.route("/")
def page():
    return render_template("module7.html")


@bp.get("/api/rig")
def get_rig():
    c = _get_calib()
    return jsonify({
        "rig": _get_rig(),
        "intrinsics": None if not c else {k: c.get(k) for k in
                                          ("fx", "fy", "image_width", "image_height", "rms_reprojection_error_px",
                                           "pattern_size_inner_corners", "square_size_mm")},
    })


@bp.post("/api/example")
def example():
    """Restore the stereo calibration that belongs to the keychain example photos."""
    shutil.copyfile(SAMPLE_RIG, RIG_FILE)
    return jsonify({"rig": _get_rig()})


@bp.get("/api/rig/download")
def download_rig():
    if not RIG_FILE.exists():
        abort(404)
    return send_file(RIG_FILE, as_attachment=True, download_name="stereo.json")


@bp.post("/api/rig/upload")
def upload_rig():
    f = request.files.get("file")
    try:
        rig = json.loads(f.read())
        for key in ("K1", "dist1", "K2", "dist2", "R", "t", "image_width", "image_height",
                    "baseline_m", "rms_px"):
            rig[key]
    except Exception:
        return _err("Not a valid stereo.json file.")
    RIG_FILE.write_text(json.dumps(rig, indent=2))
    return jsonify({"rig": rig})


@bp.post("/api/calibrate")
def calibrate():
    c = _get_calib()
    if not c:
        return _err("No camera calibration. Calibrate the camera on the Module 2 page first.")
    left = sorted(request.files.getlist("left"), key=lambda f: f.filename)
    right = sorted(request.files.getlist("right"), key=lambda f: f.filename)
    if not left or len(left) != len(right):
        return _err("Choose the same number of left and right checkerboard photos (at least 1 each).")
    try:
        cols, rows = int(request.form.get("cols", 9)), int(request.form.get("rows", 6))
        square = float(request.form.get("square_mm", 25))
        pairs = ((f"{a.filename} | {b.filename}", load_image(a.read()), load_image(b.read()))
                 for a, b in zip(left, right))
        rig = stereo.calibrate_pair(pairs, measurement.CameraModel.from_dict(c), (cols, rows), square)
    except (ValueError, OSError) as e:
        return _err(str(e))
    RIG_FILE.write_text(json.dumps(rig, indent=2))
    return jsonify({"rig": rig})


def _image_size(image_id: str) -> tuple[int, int]:
    meta = UPLOADS / f"{Path(str(image_id)).name}.json"
    if not meta.exists():
        raise ValueError("Image not found on the server; upload it again.")
    info = json.loads(meta.read_text())
    return info["width"], info["height"]


def _rig_for(image_ids) -> dict:
    """The rig, checked against (and if needed rescaled to) the photo size."""
    rig = _get_rig()
    if not rig:
        raise ValueError("No stereo calibration yet. Run step 1 first.")
    sizes = {_image_size(i) for i in image_ids}
    if len(sizes) != 1:
        raise ValueError("Left and right photos must have the same resolution and orientation.")
    w, h = sizes.pop()
    if (w, h) != (rig["image_width"], rig["image_height"]):
        for k in ("K1", "K2"):
            cam = measurement.CameraModel.from_dict({
                "camera_matrix": rig[k], "dist_coeffs": [0],
                "image_width": rig["image_width"], "image_height": rig["image_height"]})
            rig[k] = cam.for_image(w, h)[0].K.tolist()
        rig["image_width"], rig["image_height"] = w, h
    return rig


@bp.post("/api/epipolar")
def epipolar():
    j = request.get_json(force=True)
    try:
        rig = _rig_for([j["left_id"], j["right_id"]])
        return jsonify({"curves": [stereo.epipolar_curve(p, rig) for p in j["points"]]})
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))


@bp.post("/api/measure")
def measure():
    j = request.get_json(force=True)
    try:
        rig = _rig_for([j["left_id"], j["right_id"]])
        r = stereo.measure_stereo(j["left"], j["right"], rig, j.get("shape", "rect"), float(j.get("sigma_px", 2.0)))
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))
    r["baseline_m"] = rig["baseline_m"]
    return jsonify(r)
