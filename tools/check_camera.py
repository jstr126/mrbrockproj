"""Check each connected camera against the checkerboard: resolution, whether
the board is found, and how many pixels per millimetre the camera gets.
Colour bands need about 10 px/mm; below ~7 they blur together.

    python tools/check_camera.py            # saves work/camera_<index>.jpg
"""
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from resistor_reader.board import SQUARE_MM, find_corners

OUT = Path(__file__).resolve().parents[1] / "work"


def main():
    OUT.mkdir(exist_ok=True)
    found = 0
    for index in range(4):
        cap = cv2.VideoCapture(index)
        if not cap.isOpened():
            continue
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        frame = None
        for _ in range(20):                      # let exposure settle
            ok, f = cap.read()
            frame = f if ok else frame
            time.sleep(0.05)
        cap.release()
        if frame is None:
            continue
        found += 1
        path = OUT / f"camera_{index}.jpg"
        cv2.imwrite(str(path), frame)
        h, w = frame.shape[:2]
        res = find_corners(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        if res is None:
            print(f"camera {index}: {w}x{h}, no checkerboard found (saved {path})")
            continue
        plane, corners = res
        d = np.linalg.norm(corners[:, None] - corners[None], axis=2)
        np.fill_diagonal(d, np.inf)
        ppm = float(np.median(d.min(1))) / SQUARE_MM
        verdict = "good" if ppm >= 9 else "usable, move closer if you can" if ppm >= 7 else "too far: move the camera closer"
        print(f"camera {index}: {w}x{h}, board found, {ppm:.1f} px/mm "
              f"(a 1/4 W band is ~{0.55 * ppm:.0f} px wide) -> {verdict}  (saved {path})")
    if not found:
        print("No camera could be opened. On macOS, allow camera access for this terminal app in "
              "System Settings > Privacy & Security > Camera, then run again.")


if __name__ == "__main__":
    main()
