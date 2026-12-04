"""Build web/resistor_reader.html: one self-contained page that reads resistors
in the browser on any number of cameras (or on uploaded photos).

    python tools/build_web.py

Both ONNX models, every valid band code and the catalog tables the page needs
are embedded. onnxruntime-web is loaded from a CDN, so the page needs internet
access when it opens.
"""
import argparse
import base64
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from resistor_reader.board import CANVAS_PX, DETECT_SIDES, PX_PER_MM, SQUARE_MM
from resistor_reader.catalog import (BAND_CLASSES, COLOURS, POWER_SIZES, SLOTS, SORTING_RULES, code_names,
                                     format_code, valid_codes)
from resistor_reader.decode import PRIOR_WEIGHT
from resistor_reader.measure import PART_INPUT
from resistor_reader.strip import ACROSS, EXTEND, STRIP_H, STRIP_W

ROOT = Path(__file__).resolve().parents[1]


def config():
    codes = valid_codes()
    return {"square_mm": SQUARE_MM, "px_per_mm": PX_PER_MM, "canvas_px": CANVAS_PX, "part_input": PART_INPUT,
            "detect_sides": list(DETECT_SIDES), "strip_h": STRIP_H, "strip_w": STRIP_W,
            "strip_extend": EXTEND, "strip_across": ACROSS, "slots": SLOTS, "band_classes": BAND_CLASSES,
            "colours": [{"name": c["name"], "rgb": c["rgb"]} for c in COLOURS],
            "power_sizes": POWER_SIZES, "rules": SORTING_RULES, "prior_weight": PRIOR_WEIGHT,
            "codes": {"slots": [list(s) for s, _ in codes],
                      "log_prior": [round(float(np.log(p)), 4) for _, p in codes],
                      "text": [format_code(code_names(s)) for s, _ in codes]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", default=str(ROOT / "models/res_parts.onnx"))
    ap.add_argument("--bands", default=str(ROOT / "models/res_bands.onnx"))
    ap.add_argument("--out", default=str(ROOT / "web/resistor_reader.html"))
    a = ap.parse_args()
    page = (ROOT / "web/template.html").read_text()
    page = page.replace("/*CONFIG*/null", json.dumps(config(), separators=(",", ":")))
    b64 = lambda p: base64.b64encode(Path(p).read_bytes()).decode()
    page = page.replace("__PARTS_BASE64__", b64(a.parts)).replace("__BANDS_BASE64__", b64(a.bands))
    Path(a.out).write_text(page)
    print(f"wrote {a.out} ({Path(a.out).stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
