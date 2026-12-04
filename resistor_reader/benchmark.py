"""Accuracy and speed of the whole pipeline on raw camera frames.

    python -m resistor_reader.benchmark --data data/res_test_normal data/res_test_heavy --out results/resistor_benchmark.md
"""
import argparse
import csv
import json
import time
from pathlib import Path

import cv2
import numpy as np

from .catalog import SORTING_RULES, SLOTS, code_names, format_code
from .infer import ResistorReader


def pct(a, b):
    return f"{a / b:.1%}" if b else "-"


def evaluate(reader, folder):
    rows = list(csv.DictReader(open(Path(folder) / "labels.csv")))
    st = {k: 0 for k in ["n", "res_n", "neg_n", "board", "res_kept", "neg_rejected", "neg_in_bin",
                         "value_right", "power_right", "bands_right", "auto", "auto_right", "review"]}
    band_ok, band_n, times, confusions = 0, 0, [], {}
    for row in rows:
        frame = cv2.imread(str(Path(folder) / row["file"]))
        t0 = time.perf_counter()
        r = reader.read(frame)
        times.append((time.perf_counter() - t0) * 1000)
        st["n"] += 1
        st["board"] += r.get("board", False)
        st["review"] += r["bin"] == SORTING_RULES["review_bin"]
        auto = r["bin"] not in (SORTING_RULES["review_bin"], SORTING_RULES["reject_bin"])
        st["auto"] += auto
        if row["is_resistor"] != "1":
            st["neg_n"] += 1
            st["neg_rejected"] += r["bin"] == SORTING_RULES["reject_bin"]
            st["neg_in_bin"] += auto
            continue
        st["res_n"] += 1
        st["res_kept"] += r["is_resistor"]
        truth = [int(row[f"s{k + 1}"]) for k in range(SLOTS)]
        text = format_code(code_names(truth))
        if r.get("slots"):
            right = r["slots"] == truth
            st["value_right"] += right
            st["power_right"] += r["power"] == row["power"]
            band_ok += sum(a == b for a, b in zip(r["slots"], truth))
            band_n += SLOTS
            st["auto_right"] += auto and right
            if not right:
                key = f"{text} -> {r['value_text']}"
                confusions[key] = confusions.get(key, 0) + 1
    st["band_acc"] = band_ok / max(band_n, 1)
    t = np.array(times)
    st["ms"] = {"mean": float(t.mean()), "p95": float(np.percentile(t, 95)), "max": float(t.max()),
                "over_100": int((t >= 100).sum())}
    st["confusions"] = sorted(confusions.items(), key=lambda kv: -kv[1])[:10]
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", default="models/res_parts.onnx")
    ap.add_argument("--bands", default="models/res_bands.onnx")
    ap.add_argument("--data", nargs="+", required=True)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--out", default="results/resistor_benchmark.md")
    a = ap.parse_args()
    cv2.setNumThreads(a.threads)
    reader = ResistorReader(a.parts, a.bands, a.threads)
    reader.read(np.zeros((720, 1280, 3), np.uint8))           # warm up
    lines = ["# Resistor reader benchmark", "",
             "Value right: exact band code (resistance and tolerance), of all resistors. "
             "Auto-binned right: sent to a value bin and correct, of all resistors. "
             "Bin precision: of everything sent to a value bin, the share that is right.", "",
             "| Test set | Board found | Resistors recognised | Value right | Bands right | Power right "
             "| Auto-binned right | Bin precision | Non-resistors rejected | Non-resistors in a value bin "
             "| Sent to REVIEW | ms mean / p95 / max | Frames >= 100 ms |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    raw = {}
    for folder in a.data:
        s = evaluate(reader, folder)
        raw[folder] = s
        line = (f"| {Path(folder).name} | {pct(s['board'], s['n'])} | {pct(s['res_kept'], s['res_n'])} | "
                f"{pct(s['value_right'], s['res_n'])} | {s['band_acc']:.1%} | {pct(s['power_right'], s['res_n'])} | "
                f"{pct(s['auto_right'], s['res_n'])} | {pct(s['auto_right'], s['auto'])} | "
                f"{pct(s['neg_rejected'], s['neg_n'])} | {pct(s['neg_in_bin'], s['neg_n'])} | {pct(s['review'], s['n'])} | "
                f"{s['ms']['mean']:.0f} / {s['ms']['p95']:.0f} / {s['ms']['max']:.0f} | {s['ms']['over_100']}/{s['n']} |")
        lines.append(line)
        print(line, flush=True)
    lines += ["", "Most common value mistakes (truth -> read):", ""]
    for folder, s in raw.items():
        lines.append(f"- {Path(folder).name}: " + "; ".join(f"{k} ({v})" for k, v in s["confusions"]))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("\n".join(lines) + "\n")
    Path(a.out).with_suffix(".json").write_text(json.dumps(raw, indent=2))
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
