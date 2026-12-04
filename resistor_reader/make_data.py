"""Render training samples (canvas, mask, band strip) or raw test frames.

    python -m resistor_reader.make_data --out data/res_train --n 24000
    python -m resistor_reader.make_data --out data/res_test_normal --n 400 --frames --heavy-frac 0 --seed 99
"""
import argparse
import csv
import os
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

from .catalog import SLOTS
from .sim import make_sample

FIELDS = ["file", "mask", "strip", "is_resistor", "kind", *[f"s{i + 1}" for i in range(SLOTS)],
          "body_length_mm", "body_diameter_mm", "power", "heavy"]
STRIP_SCALE = 196.0          # strips are stored as uint8 PNG: value * STRIP_SCALE


def render(job):
    i, seed, out, heavy_frac, frames = job
    cv2.setNumThreads(1)
    rng = np.random.default_rng([seed, i])
    heavy = rng.uniform() < heavy_frac
    canvas, mask, strip, info, cam = make_sample(rng, heavy=heavy, jitter=not frames)
    row = {"is_resistor": info["is_resistor"], "kind": info["kind"],
           **{f"s{k + 1}": v for k, v in enumerate(info["slots"])},
           "body_length_mm": round(info["body_length_mm"], 3), "body_diameter_mm": round(info["body_diameter_mm"], 3),
           "power": info["power"], "heavy": int(heavy), "mask": "", "strip": ""}
    if frames:                                   # raw camera frames for end-to-end tests
        row["file"] = f"frame_{i:06d}.jpg"
        cv2.imwrite(str(Path(out) / row["file"]), cam, [cv2.IMWRITE_JPEG_QUALITY, 95])
        return row
    row["file"], row["mask"] = f"canvas_{i:06d}.jpg", f"masks/{i:06d}.png"
    cv2.imwrite(str(Path(out) / row["file"]), canvas, [cv2.IMWRITE_JPEG_QUALITY, 93])
    cv2.imwrite(str(Path(out) / row["mask"]), mask)
    if strip is not None:
        row["strip"] = f"strips/{i:06d}.png"
        cv2.imwrite(str(Path(out) / row["strip"]), np.clip(strip * STRIP_SCALE, 0, 255).astype(np.uint8))
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=24000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--heavy-frac", type=float, default=0.3)
    ap.add_argument("--frames", action="store_true", help="save raw camera frames (test sets)")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    a = ap.parse_args()
    out = Path(a.out)
    for sub in ("masks", "strips"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    jobs = [(i, a.seed, str(out), a.heavy_frac, a.frames) for i in range(a.n)]
    with open(out / "labels.csv", "w", newline="") as f, Pool(a.workers) as pool:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for k, row in enumerate(pool.imap(render, jobs, chunksize=8), 1):
            w.writerow(row)
            if k % 1000 == 0:
                f.flush()
                print(f"{k} / {a.n}", flush=True)
    print(f"wrote {a.n} samples to {out}")


if __name__ == "__main__":
    main()
