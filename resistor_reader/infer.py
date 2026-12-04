"""Runtime: camera frame -> resistance, tolerance, power and sorting bin.
Needs only numpy, OpenCV and onnxruntime (runs on a Raspberry Pi)."""
import cv2
import numpy as np

from .board import BoardTracker, detect_board, rectify
from .catalog import SORTING_RULES, nearest_power
from .decode import best_code, log_softmax
from .measure import PART_INPUT, body_geometry
from .strip import extract, white_point


def _softmax(z):
    e = np.exp(z - z.max(-1, keepdims=True))
    return e / e.sum(-1, keepdims=True)


def sort_bin(r):
    rules = SORTING_RULES
    if not r["is_resistor"]:
        return rules["reject_bin"] if r["resistor_conf"] >= rules["min_resistor_conf"] else rules["review_bin"]
    if r.get("geometry_missing") or r["resistor_conf"] < rules["min_resistor_conf"] \
            or r["code_conf"] < rules["min_code_conf"]:
        return rules["review_bin"]
    return r["value_text"]


class ResistorReader:
    def __init__(self, parts_onnx, bands_onnx, threads=0):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        make = lambda p: ort.InferenceSession(str(p), opts, providers=["CPUExecutionProvider"])
        self.parts, self.bands = make(parts_onnx), make(bands_onnx)

    def parts_raw(self, canvas_bgr):
        small = cv2.resize(canvas_bgr, (PART_INPUT, PART_INPUT), interpolation=cv2.INTER_AREA)
        x = np.ascontiguousarray(small[:, :, ::-1].transpose(2, 0, 1))[None].astype(np.float32) / 255
        logits, mask = self.parts.run(None, {"canvas": x})
        return _softmax(logits[0]), _softmax(mask[0].transpose(1, 2, 0)).transpose(2, 0, 1)

    def band_logits(self, strip):
        x = np.ascontiguousarray(strip[:, :, ::-1].transpose(2, 0, 1))[None].astype(np.float32)
        x = np.concatenate([x, x[..., ::-1]])                 # both reading directions
        logits = self.bands.run(None, {"strip": np.ascontiguousarray(x)})[0]
        return log_softmax(logits).mean(0)

    def read_canvas(self, canvas, frame, matrix):
        resistor_p, mask = self.parts_raw(canvas)
        r = {"is_resistor": bool(resistor_p[1] >= .5), "resistor_conf": float(resistor_p.max()), "mask": mask}
        if not r["is_resistor"]:
            r["label"] = "not a resistor"
            r["bin"] = sort_bin(r)
            return r
        g = body_geometry(mask)
        if g is None:
            r.update(geometry_missing=True, code_conf=0.0, label="resistor (body not measurable)")
            r["bin"] = sort_bin(r)
            return r
        strip = extract(frame, matrix, g["p0"], g["p1"], g["diameter_px"], white_point(canvas))
        code = best_code(self.band_logits(strip))
        power, off = nearest_power(g["length_mm"], g["diameter_mm"])
        r.update(geometry=g, strip=strip, bands=code["bands"], ohms=code["ohms"], value_text=code["text"],
                 code_conf=code["code_conf"], band_conf=code["band_conf"], alternative=code["alternative"],
                 slots=code["slots"], power=power["name"], power_fit=off,
                 body_mm=(g["length_mm"], g["diameter_mm"]),
                 label=f"{code['text']}, {power['name']}")
        r["bin"] = sort_bin(r)
        return r

    def read(self, frame, tracker=None):
        """Full pipeline for one BGR frame. Pass a BoardTracker for live video."""
        H = tracker(frame) if tracker is not None else detect_board(frame)
        if H is None:
            return {"board": False, "is_resistor": False, "bin": SORTING_RULES["review_bin"], "label": "no board"}
        canvas, matrix = rectify(frame, H, return_matrix=True)
        r = self.read_canvas(canvas, frame, matrix)
        r.update(board=True, canvas=canvas)
        return r


__all__ = ["ResistorReader", "BoardTracker", "sort_bin"]
