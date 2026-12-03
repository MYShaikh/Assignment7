# CSc 8830 Computer Vision: Assignment 7

> **Author:** Mohammad Yusuf I Shaikh

Builds on the Module 2 code (https://github.com/MYShaikh/Module2), copied here so that all demos stay on one web page.

| Part | Status | Web app | Code |
|---|---|---|---|
| 1. Object size from calibrated stereo | keychain measured 6.74 x 3.27 cm (ruler 6.67 x 3.18 cm) | `/module7/` | `cvcore/stereo.py`, `webapp/module7.py`, `scripts/stereo_measure.py` |
| 2. Uncalibrated stereo derivation | handwritten, appended to the PDF report | | |
| 3. Room dimensions from video | bed segment measured 93.6 cm (tape 91 cm, no-turn option) | `/module7/room/` | `cvcore/room.py`, `webapp/module7_room.py`, `scripts/room_measure.py` |

## Data

| File | Used for |
|---|---|
| `media/keychain_left.jpeg`, `media/keychain_right.jpeg` | Part 1: stereo calibration (board) and measurement (keychain) |
| `media/calibration_checkerboard.mp4` | Part 3: video camera calibration (7 x 7 inner corners, 22.22 mm squares) |
| `media/bed.mp4` | Part 3: frames at 0 s and 20.8 s, camera shift 60.96 cm |
| `media/corridor.mp4` | Part 3: frames at 0 s and 15.6 s, camera shift 52.39 cm |
| `data/stereo_rig.json`, `data/video_calibration.json` | Calibration results obtained from the files above |

The audio tracks were removed from the videos; the picture data is unchanged.

## Run

```bash
pip install -r requirements.txt
python -m webapp.app              # http://127.0.0.1:5000
python tests/test_stereo.py       # synthetic self-tests, should print RESULT: PASS
python tests/test_room.py
```

## Web demo

**Live demo:** https://csc8830-assignment7.onrender.com (Render free plan, so the first visit after a quiet period takes about a minute).

Deploy your own copy: https://render.com/deploy?repo=https://github.com/MYShaikh/Assignment7

The camera pose for the room videos is estimated from image features, and a server with a different OpenCV build can find different matches than a laptop. On the bed example both gave 93.1 to 93.2 cm for the same clicks; the corridor pose differs more, so its length depends on where it is run.

Both Assignment 7 pages have example buttons that load the files in `media/` with their calibrations, so a visitor needs no files of their own. The demo keeps one shared state for all visitors.

## Method (Part 1)

1. Intrinsics K and distortion come from the Module 2 checkerboard calibration (`data/calibration.json`).
2. `cv2.stereoCalibrate` with fixed intrinsics gives the pose of camera 2, `P2 = R P1 + t`, from checkerboard pairs.
3. Matched points are undistorted and triangulated with `M1 = [I|0]`, `M2 = [R|t]`, giving (X, Y, Z) per point.
4. Sizes are 3-D distances: rectangle width and height, circle diameter (plane fit, then circle fit), or every polygon edge.

## Capture

* Same phone, 1x lens, resolution and orientation as the intrinsic calibration.
* Two fixed positions about 10 to 30 cm apart. Checkerboard pair and object pairs must come from the same positions.
* The scene must be still between the left and right shots.

## Method (Part 3)

1. Intrinsics come from a checkerboard **video** (video mode crops the sensor).
2. The sharpest frame near each chosen time gives the two views; the room is static, so they need not be simultaneous.
3. Camera pose: SIFT matches, essential matrix (RANSAC), then Levenberg-Marquardt refinement of R and the direction of t on all inliers. The tape-measured camera shift sets the scale. A checkerboard in both frames can be used instead.
   Option "slid without turning" assumes R = I and estimates only the direction of t. It helps when most features are far away and a small turn cannot be told apart from a sideways shift. It is biased if the camera did turn, so check it against a tape-measured length.
4. The two ends of each wall dimension are clicked in both views and triangulated.

Limits: every length is proportional to the entered camera shift (1 cm error in 30 cm is about 3 %); short segments along the viewing direction are less accurate than lengths across it; the checkerboard video must cover the frame corners.

## References

* Z. Zhang, "A flexible new technique for camera calibration," IEEE TPAMI 22(11), 2000.
* R. Hartley and A. Zisserman, *Multiple View Geometry in Computer Vision*, 2nd ed., Cambridge University Press, 2004.
* D. Nister, "An efficient solution to the five-point relative pose problem," IEEE TPAMI 26(6), 2004.
* D. Lowe, "Distinctive image features from scale-invariant keypoints," IJCV 60(2), 2004.
* OpenCV documentation, Camera Calibration and 3D Reconstruction: https://docs.opencv.org/4.x/d9/d0c/group__calib3d.html
