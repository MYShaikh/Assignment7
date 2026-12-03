"""
README - webapp/module7_room.py   (Assignment 7, Problem 3: room dimensions)
============================================================================
Flask blueprint mounted at /module7/room by webapp/app.py.

Run (from the repo root):
    pip install -r requirements.txt
    python -m webapp.app          # then open http://127.0.0.1:5000/module7/room/

State: uploaded videos and the video calibration live in data/webapp_state/.
All computer-vision work is in cvcore/room.py and cvcore/stereo.py.
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request

from cvcore import measurement, room, stereo
from cvcore.imageio import load_image, to_jpeg_bytes

from .module2 import ROOT, STATE, UPLOADS

VIDEOS = STATE / "videos"
CALIB_FILE = STATE / "video_calibration.json"
VIDEOS.mkdir(parents=True, exist_ok=True)

SAMPLE_CALIB = ROOT / "data" / "video_calibration.json"  # calibration of the videos in media/
if not CALIB_FILE.exists() and SAMPLE_CALIB.exists():  # fresh server: start with the sample
    shutil.copyfile(SAMPLE_CALIB, CALIB_FILE)
EXAMPLES = {
    "bed": {"t_left": 0, "t_right": 20.8, "baseline_cm": 60.96, "no_turn": True},
    "corridor": {"t_left": 0, "t_right": 15.6, "baseline_cm": 52.39, "no_turn": False},
}

bp = Blueprint("module7_room", __name__, template_folder="templates")


def _err(msg: str, code: int = 400):
    return jsonify({"error": msg}), code


def _calib() -> dict | None:
    return json.loads(CALIB_FILE.read_text()) if CALIB_FILE.exists() else None


def _camera() -> measurement.CameraModel:
    c = _calib()
    if not c:
        raise ValueError("Calibrate the video camera first (step 1).")
    return measurement.CameraModel.from_dict(c)


def _summary(c: dict | None) -> dict | None:
    if not c:
        return None
    return {k: c.get(k) for k in ("image_width", "image_height", "fx", "fy", "rms_reprojection_error_px",
                                  "used_images", "pattern_size_inner_corners", "square_size_mm")}


def _video_path(video_id) -> Path:
    for p in VIDEOS.glob(f"{Path(str(video_id)).name}.*"):
        return p
    raise ValueError("Video not found on the server; upload it again.")


def _frame_path(image_id) -> Path:
    p = UPLOADS / f"{Path(str(image_id)).name}.jpg"
    if not p.exists():
        raise ValueError("Frame not found on the server; grab it again.")
    return p


@bp.route("/")
def page():
    return render_template("module7_room.html")


@bp.get("/api/calibration")
def calibration_get():
    return jsonify({"calibration": _summary(_calib())})


@bp.post("/api/calibration")
def calibration_upload():
    try:
        d = json.loads(request.files["file"].read())
        measurement.CameraModel.from_dict(d)
    except Exception:
        return _err("Not a valid calibration file.")
    CALIB_FILE.write_text(json.dumps(d, indent=2))
    return jsonify({"calibration": _summary(d)})


@bp.post("/api/example/<name>")
def example(name):
    """Load one of the assignment videos with the settings used for it."""
    if name not in EXAMPLES:
        return _err("Unknown example.", 404)
    shutil.copyfile(SAMPLE_CALIB, CALIB_FILE)
    vid = f"example-{name}"
    path = VIDEOS / f"{vid}.mp4"
    if not path.exists():
        shutil.copyfile(ROOT / "media" / f"{name}.mp4", path)
    return jsonify({"calibration": _summary(_calib()), "video": {"id": vid, **room.video_info(path)},
                    **EXAMPLES[name]})


@bp.post("/api/video")
def video_upload():
    f = request.files.get("video")
    if not f:
        return _err("No video uploaded.")
    vid = uuid.uuid4().hex[:12]
    ext = Path(f.filename or "").suffix.lower()
    if ext not in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"):
        return _err("Upload a video file (mp4, mov, avi, mkv or webm).")
    path = VIDEOS / f"{vid}{ext}"
    f.save(path)
    try:
        info = room.video_info(path)
    except ValueError as e:
        path.unlink(missing_ok=True)
        return _err(str(e))
    return jsonify({"id": vid, "name": f.filename, **info})


@bp.post("/api/calibrate")
def calibrate():
    j = request.get_json(force=True)
    try:
        d = room.calibrate_from_video(_video_path(j["video_id"]), (int(j["cols"]), int(j["rows"])),
                                      float(j["square_mm"]))
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))
    CALIB_FILE.write_text(json.dumps(d, indent=2))
    return jsonify({"calibration": _summary(d)})


@bp.post("/api/frame")
def frame():
    j = request.get_json(force=True)
    try:
        img = room.grab_frame(_video_path(j["video_id"]), float(j["time_s"]))
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))
    iid = uuid.uuid4().hex[:12]
    (UPLOADS / f"{iid}.jpg").write_bytes(to_jpeg_bytes(img, None, 95))
    return jsonify({"id": iid, "url": f"uploads/{iid}.jpg", "width": img.shape[1], "height": img.shape[0]})


@bp.post("/api/pose")
def pose():
    j = request.get_json(force=True)
    try:
        cam = _camera()
        left, right = load_image(_frame_path(j["left_id"])), load_image(_frame_path(j["right_id"]))
        if j.get("method") == "board":
            rig = stereo.calibrate_pair([("frames", left, right)], cam, (int(j["cols"]), int(j["rows"])),
                                        float(j["square_mm"]))
            rig["method"], rig["warnings"] = "checkerboard", []
        else:
            rig = room.pose_from_scene(left, right, cam, float(j["baseline_m"]), bool(j.get("no_turn")))
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))
    return jsonify({"rig": rig})


@bp.post("/api/epipolar")
def epipolar():
    j = request.get_json(force=True)
    try:
        return jsonify({"curves": [stereo.epipolar_curve(p, j["rig"]) for p in j["points"]]})
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))


@bp.post("/api/measure")
def measure():
    j = request.get_json(force=True)
    try:
        r = stereo.measure_stereo(j["left"], j["right"], j["rig"], "polygon")
        if len(j["left"]) != 2:
            raise ValueError("Click exactly 2 end points in each frame.")
    except (ValueError, KeyError, TypeError) as e:
        return _err(str(e))
    return jsonify(r)
