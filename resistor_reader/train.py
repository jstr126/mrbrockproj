"""Train PartNet (--stage parts) or BandNet (--stage bands) on rendered data.

    python -m resistor_reader.train --stage parts --data data/res_train --out models/res_parts.pt
    python -m resistor_reader.train --stage bands --data data/res_train --out models/res_bands.pt
"""
import argparse
import csv
import json
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from .catalog import NONE, SLOTS
from .decode import best_code
from .make_data import STRIP_SCALE
from .model import PART_INPUT, BandNet, PartNet, save


def pick_device():
    return "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"


class Parts(Dataset):
    def __init__(self, folder, rows, train):
        self.folder, self.rows, self.train = Path(folder), rows, train

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        img = cv2.imread(str(self.folder / r["file"]))
        img = cv2.resize(img, (PART_INPUT, PART_INPUT), interpolation=cv2.INTER_AREA)
        mask = cv2.imread(str(self.folder / r["mask"]), cv2.IMREAD_GRAYSCALE)
        mask = cv2.resize(mask, (PART_INPUT // 2, PART_INPUT // 2), interpolation=cv2.INTER_NEAREST)
        x = torch.from_numpy(np.ascontiguousarray(img[:, :, ::-1].transpose(2, 0, 1)).astype(np.float32) / 255)
        m = torch.from_numpy(mask.astype(np.int64))
        if self.train:                                  # keeps mm per pixel
            k = int(torch.randint(4, (1,)))
            x, m = torch.rot90(x, k, (1, 2)), torch.rot90(m, k, (0, 1))
            if torch.rand(1) < 0.5:
                x, m = x.flip(2), m.flip(1)
            x = (x * (0.85 + 0.3 * torch.rand(1))).clamp(0, 1)
        return x, int(r["is_resistor"]), m


class Strips(Dataset):
    def __init__(self, folder, rows, train):
        self.folder, self.rows, self.train = Path(folder), rows, train

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        s = cv2.imread(str(self.folder / r["strip"])).astype(np.float32) / STRIP_SCALE
        x = torch.from_numpy(np.ascontiguousarray(s[:, :, ::-1].transpose(2, 0, 1)))
        y = torch.tensor([int(r[f"s{k + 1}"]) for k in range(SLOTS)])
        if self.train:
            if torch.rand(1) < 0.5:                     # reading order does not depend on direction
                x = x.flip(2)
            if torch.rand(1) < 0.5:
                x = x.flip(1)
            x = x * (1 + 0.05 * torch.randn(3, 1, 1)) * (0.9 + 0.2 * torch.rand(1))
        return x, y


def mask_loss(logits, target):
    ce = F.cross_entropy(logits, target, weight=logits.new_tensor([0.1, 2.0, 1.0]))
    prob = logits.softmax(1)
    truth = F.one_hot(target, 3).permute(0, 3, 1, 2).float()
    inter, union = (prob * truth).sum((0, 2, 3)), (prob + truth).sum((0, 2, 3))
    dice = 1 - ((2 * inter + 1) / (union + 1))[1:].mean()
    return ce + dice


@torch.no_grad()
def evaluate(stage, model, loader, device):
    model.eval()
    if stage == "parts":
        ok, n, inter, union = 0, 0, np.zeros(3), np.zeros(3)
        for x, y, m in loader:
            logits, mask = model(x.to(device))
            ok += (logits.argmax(1).cpu() == y).sum().item()
            n += len(y)
            pred = mask.argmax(1).cpu()
            for k in (1, 2):
                inter[k] += ((pred == k) & (m == k)).sum().item()
                union[k] += ((pred == k) | (m == k)).sum().item()
        iou = inter[1:] / np.maximum(union[1:], 1)
        return {"resistor_acc": ok / n, "body_iou": iou[0], "lead_iou": iou[1],
                "score": ok / n + iou[0]}
    slots_ok, all_ok, code_ok, n = 0, 0, 0, 0
    for x, y in loader:
        logits = model(x.to(device)).cpu()
        pred = logits.argmax(2)
        slots_ok += (pred == y).sum().item()
        all_ok += (pred == y).all(1).sum().item()
        for lg, t in zip(logits.numpy(), y.numpy()):
            code_ok += best_code(lg)["slots"] == t.tolist()
        n += len(y)
    return {"band_acc": slots_ok / (n * SLOTS), "all_bands": all_ok / n, "code_acc": code_ok / n, "score": code_ok / n}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["parts", "bands"], required=True)
    ap.add_argument("--data", nargs="+", default=["data/res_train"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--val-frac", type=float, default=0.08)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--device", default=pick_device())
    a = ap.parse_args()
    torch.manual_seed(0)
    cv2.setNumThreads(1)

    trains, vals = [], []
    for folder in a.data:
        rows = list(csv.DictReader(open(Path(folder) / "labels.csv")))
        if a.stage == "bands":
            rows = [r for r in rows if r["strip"]]
        idx = np.random.default_rng(0).permutation(len(rows))
        n_val = int(len(rows) * a.val_frac)
        cls = Parts if a.stage == "parts" else Strips
        vals.append(cls(folder, [rows[i] for i in idx[:n_val]], False))
        trains.append(cls(folder, [rows[i] for i in idx[n_val:]], True))
    train_ds, val_ds = torch.utils.data.ConcatDataset(trains), torch.utils.data.ConcatDataset(vals)
    train_dl = DataLoader(train_ds, a.batch, shuffle=True, num_workers=a.workers, drop_last=True, persistent_workers=a.workers > 0)
    val_dl = DataLoader(val_ds, a.batch, num_workers=a.workers)
    print(f"{a.stage}: {len(train_ds)} train, {len(val_ds)} validation on {a.device}", flush=True)

    model = (PartNet(pretrained=True) if a.stage == "parts" else BandNet()).to(a.device)
    opt = torch.optim.AdamW(model.parameters(), a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.epochs * len(train_dl), pct_start=0.15)
    best, history = -1.0, []
    for epoch in range(1, a.epochs + 1):
        model.train()
        t0, total = time.time(), 0.0
        for step, batch in enumerate(train_dl, 1):
            if a.stage == "parts":
                x, y, m = (b.to(a.device) for b in batch)
                logits, mask = model(x)
                loss = F.cross_entropy(logits, y) + mask_loss(mask, m)
            else:
                x, y = (b.to(a.device) for b in batch)
                logits = model(x)
                # 'none' only ever fills slot 5; weight the colour slots normally
                loss = F.cross_entropy(logits.reshape(-1, logits.shape[-1]), y.reshape(-1))
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            total += loss.item()
            if step % 100 == 0:
                print(f"  epoch {epoch} step {step}/{len(train_dl)} loss {total / step:.4f}", flush=True)
        metrics = evaluate(a.stage, model, val_dl, a.device)
        metrics.update(epoch=epoch, train_loss=total / len(train_dl), minutes=(time.time() - t0) / 60)
        history.append(metrics)
        print(f"epoch {epoch}: " + "  ".join(f"{k} {v:.4f}" if isinstance(v, float) else f"{k} {v}"
                                             for k, v in metrics.items()), flush=True)
        if metrics["score"] > best:
            best = metrics["score"]
            save(model, a.out, {"stage": a.stage, "metrics": metrics, "data": a.data})
            print(f"  saved {a.out}", flush=True)
        Path(a.out).with_suffix(".history.json").write_text(json.dumps(history, indent=2))


if __name__ == "__main__":
    main()
