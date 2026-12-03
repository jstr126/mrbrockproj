"""Build web/bolt_sizer.html: one self-contained page that runs the bolt sorter
in the browser on any number of cameras (or on uploaded photos).

    python tools/build_web.py [--model models/boltnet_v3_refined.onnx]

The ONNX model, its measurement calibration and the catalog tables it needs
are embedded in the page. onnxruntime-web is loaded from a CDN, so the page
needs internet access the first time it opens.
"""
import argparse
import base64
import json
import sys
from pathlib import Path

import onnxruntime as ort

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bolt_sizer.board import CANVAS_PX, DETECT_MAX_SIDE, PX_PER_MM, SQUARE_MM
from bolt_sizer.catalog import CATALOG
from bolt_sizer.standards import (HEAD_TYPE_NAMES, HEAD_TYPES, INCH, SYSTEM_NAMES, THREADS,
                                  format_inches, lengths_mm)

ROOT = Path(__file__).resolve().parents[1]


def config(model_path):
    meta = ort.InferenceSession(str(model_path)).get_modelmeta().custom_metadata_map
    if json.loads(meta["head_types"]) != HEAD_TYPES:
        raise ValueError("ONNX head order differs from the active catalog")
    systems = []
    for system in (0, 1):
        lengths = lengths_mm(system)
        systems.append({
            "name": SYSTEM_NAMES[system],
            "threads": [{"name": t.name, "diameter_mm": t.diameter_mm, "pitch_mm": t.pitch_mm}
                        for t in THREADS[system]],
            "lengths": lengths,
            # Display text for each length, exactly as format_label writes it.
            "length_text": [f"{L:g}" if system == 0 else f"{format_inches(L / INCH)}\"" for L in lengths],
        })
    return {"model": Path(model_path).name, "square_mm": SQUARE_MM, "px_per_mm": PX_PER_MM,
            "canvas_px": CANVAS_PX, "detect_max_side": DETECT_MAX_SIDE,
            "head_types": HEAD_TYPES, "head_names": [HEAD_TYPE_NAMES[h] for h in HEAD_TYPES],
            "systems": systems, "rules": CATALOG["sorting_rules"],
            "calibration": json.loads(meta.get("measurement_calibration", "null"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(ROOT / "models/boltnet_v3_refined.onnx"))
    ap.add_argument("--out", default=str(ROOT / "web/bolt_sizer.html"))
    a = ap.parse_args()
    page = (ROOT / "web/template.html").read_text()
    page = page.replace("/*CONFIG*/null", json.dumps(config(a.model)))
    page = page.replace("__MODEL_BASE64__", base64.b64encode(Path(a.model).read_bytes()).decode())
    Path(a.out).write_text(page)
    print(f"wrote {a.out} ({Path(a.out).stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
