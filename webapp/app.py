"""
README - webapp/app.py   (web demonstration for all CSc 8830 assignments)
=========================================================================
Flask web application. The home page ("/") lists every assignment module;
each module is a Flask Blueprint mounted under /moduleN. Module 2 provides:

    /module2#calibrate   Step 1  upload checkerboard photos -> OpenCV calibration
    /module2#measure     Step 2  upload a photo, click the object's corners,
                                 enter the distance -> real width / height
    /module2#validate    Step 3  validation log (>= 20 measurements), error
                                 statistics and charts, CSV import / export
    /module2#theory      Theory  two-camera derivation + live numerical check

Run locally (from the repo root):
    pip install -r requirements.txt
    python -m webapp.app                 # http://127.0.0.1:5000
    python -m webapp.app --host 0.0.0.0  # reachable from your phone on the same Wi-Fi

Production (Render / Railway / any Docker host):
    gunicorn -w 1 --threads 4 -t 300 -b 0.0.0.0:$PORT webapp.app:app

State (current calibration, validation log, uploaded photos) is kept on disk
in data/webapp_state/. It is single-user by design: this is a course demo.

Adding a future module: create webapp/moduleN.py with a Blueprint, register it
below and append an entry to MODULES.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from flask import Flask, render_template, send_from_directory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from webapp.module2 import bp as module2_bp  # noqa: E402
from webapp.module7 import bp as module7_bp  # noqa: E402
from webapp.module7_room import bp as room_bp  # noqa: E402

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 400 * 1024 * 1024  # 25 phone photos at full resolution
app.register_blueprint(module2_bp, url_prefix="/module2")
app.register_blueprint(module7_bp, url_prefix="/module7")
app.register_blueprint(room_bp, url_prefix="/module7/room")

# Registry shown on the home page. Add a dict per assignment module.
MODULES = [
    {
        "number": 2,
        "title": "Camera calibration and single-view metrology",
        "summary": "Calibrate a smartphone camera, measure real object dimensions from one photo "
                   "using perspective projection, validate on 20 measurements, and derive the "
                   "two-camera projection relation.",
        "url": "/module2/",
        "steps": ["Calibrate", "Measure", "Validate", "Theory"],
    },
    {
        "number": 7,
        "title": "Object size from calibrated stereo",
        "summary": "Estimate the depth Z of points from two calibrated views, then the width and height, "
                   "diameter or edge lengths of an object.",
        "url": "/module7/",
        "steps": ["Stereo calibration", "Measure"],
    },
    {
        "number": 7,
        "title": "Room dimensions from video",
        "summary": "Take two views of each wall from videos and measure the room's length, width and height.",
        "url": "/module7/room/",
        "steps": ["Video calibration", "Frames", "Camera pose", "Measure room"],
    },
]


@app.route("/")
def home():
    return render_template("home.html", modules=MODULES)


@app.route("/media/<path:name>")
def media(name):
    """The assignment's own photos and videos (used by the example buttons)."""
    return send_from_directory(ROOT / "media", name)


@app.errorhandler(413)
def too_large(_):
    return {"error": "Upload too large (limit 400 MB). Send fewer or smaller photos."}, 413


def main():
    ap = argparse.ArgumentParser(description="CSc 8830 web demo")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    app.run(host=a.host, port=a.port, debug=a.debug)


if __name__ == "__main__":
    main()
