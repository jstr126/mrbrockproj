"""Read resistors live from one or more cameras. Runs on a Raspberry Pi 3
(numpy, OpenCV and onnxruntime only).

    python -m resistor_reader.live --camera 0 1           # two USB cameras, with a window
    python -m resistor_reader.live --camera 0 --headless  # print readings only (no display)
    python -m resistor_reader.live --picamera             # Pi camera module

A value is reported once it reads the same on --stable frames in a row. The
board is tracked between frames (optical flow), so full board detection only
runs every --redetect frames, which matters on a slow Pi.
"""
import argparse
import time

import cv2
import numpy as np

from .board import BoardTracker, Undistorter
from .camera import draw_lines, open_camera
from .infer import ResistorReader


class Station:
    """One camera with its own board tracker and stable-reading state."""
    def __init__(self, name, camera, undistort, redetect, stable):
        self.name, self.camera, self.undistort = name, camera, undistort
        self.tracker = BoardTracker(redetect_every=redetect)
        self.stable, self.history, self.reported = stable, [], None

    def step(self, reader):
        frame = self.camera.read()
        if self.undistort is not None:
            frame = self.undistort(frame)
        t0 = time.perf_counter()
        r = reader.read(frame, tracker=self.tracker)
        r["ms"] = (time.perf_counter() - t0) * 1000
        self.history = (self.history + [r["bin"]])[-self.stable:]
        settled = len(self.history) == self.stable and len(set(self.history)) == 1
        changed = settled and r["bin"] != self.reported
        if changed:
            self.reported = r["bin"]
        return frame, r, changed


def describe(r):
    if not r.get("board"):
        return "no checkerboard in view"
    if not r["is_resistor"]:
        return f"not a resistor ({r['resistor_conf']:.0%})"
    if r.get("geometry_missing"):
        return "resistor, body not measurable"
    return (f"{r['value_text']}  {' '.join(r['bands'])}  ~{r['power']}  "
            f"code {r['code_conf']:.0%}  resistor {r['resistor_conf']:.0%}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", default="models/res_parts.onnx")
    ap.add_argument("--bands", default="models/res_bands.onnx")
    ap.add_argument("--camera", type=int, nargs="+", default=[0], help="one or more camera indices")
    ap.add_argument("--picamera", action="store_true", help="use the Pi camera module (one)")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--calib", nargs="*", default=[], help="camera_calib.npz per camera, in --camera order")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--redetect", type=int, default=30, help="full board detection every N frames")
    ap.add_argument("--stable", type=int, default=3, help="frames that must agree before reporting")
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()
    cv2.setNumThreads(a.threads)
    reader = ResistorReader(a.parts, a.bands, a.threads)
    sources = [("picam", open_camera(picamera=True, width=a.width, height=a.height))] if a.picamera else \
        [(f"cam{i}", open_camera(i, a.width, a.height)) for i in a.camera]
    stations = [Station(name, cam, Undistorter(a.calib[k]) if k < len(a.calib) else None, a.redetect, a.stable)
                for k, (name, cam) in enumerate(sources)]
    print(f"reading from {', '.join(s.name for s in stations)}; Ctrl-C to stop", flush=True)
    try:
        while True:
            views = []
            for s in stations:                   # round robin: one frame per camera per pass
                frame, r, changed = s.step(reader)
                if changed:
                    print(f"{time.strftime('%H:%M:%S')} {s.name}: {r['bin']}  |  {describe(r)}  "
                          f"({r['ms']:.0f} ms)", flush=True)
                if not a.headless:
                    view = frame.copy()
                    draw_lines(view, [f"{s.name}: {s.reported or '...'}", describe(r), f"{r['ms']:.0f} ms"])
                    views.append(cv2.resize(view, (640, int(640 * view.shape[0] / view.shape[1]))))
            if not a.headless:
                cv2.imshow("resistor reader", np.vstack(views) if len(views) > 1 else views[0])
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        for s in stations:
            s.camera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
