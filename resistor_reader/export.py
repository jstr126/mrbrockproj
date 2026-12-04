"""Export the trained networks to fp32 ONNX and check them against torch.

    python -m resistor_reader.export --parts models/res_parts.pt --bands models/res_bands.pt
"""
import argparse
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

from .measure import PART_INPUT
from .model import BandNet, PartNet, load
from .strip import STRIP_H, STRIP_W


def export(model, dummy, path, input_name, output_names):
    torch.onnx.export(model, (dummy,), path, input_names=[input_name], output_names=output_names,
                      dynamic_axes={input_name: {0: "batch"}, **{o: {0: "batch"} for o in output_names}},
                      opset_version=17, dynamo=False)
    with torch.no_grad():
        ref = [t.numpy() for t in (model(dummy) if isinstance(model(dummy), tuple) else (model(dummy),))]
    got = ort.InferenceSession(str(path)).run(None, {input_name: dummy.numpy()})
    diff = max(float(np.abs(a - b).max()) for a, b in zip(ref, got))
    print(f"wrote {path} ({Path(path).stat().st_size / 1e6:.1f} MB), max torch diff {diff:.2e}")
    if diff > 1e-3:
        raise ValueError("ONNX output differs from torch")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", default="models/res_parts.pt")
    ap.add_argument("--bands", default="models/res_bands.pt")
    a = ap.parse_args()
    parts, _ = load(PartNet, a.parts)
    bands, _ = load(BandNet, a.bands)
    export(parts, torch.rand(1, 3, PART_INPUT, PART_INPUT), Path(a.parts).with_suffix(".onnx"), "canvas",
           ["resistor", "mask"])
    export(bands, torch.rand(2, 3, STRIP_H, STRIP_W), Path(a.bands).with_suffix(".onnx"), "strip", ["bands"])


if __name__ == "__main__":
    main()
