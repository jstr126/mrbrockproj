"""Body axis, end points, length and diameter from PartNet's mask. No torch."""
import cv2
import numpy as np

from .board import CANVAS_PX, PX_PER_MM

PART_INPUT = 256                       # PartNet input size (canvas downscaled 2x)
MASK_PX = PART_INPUT // 2
SCALE = CANVAS_PX / MASK_PX            # canvas px per mask px


def _crossings(values, threshold=0.5):
    inside = np.flatnonzero(values >= threshold)
    if not len(inside):
        return None
    lo, hi = int(inside[0]), int(inside[-1])
    left, right = lo - .5, hi + .5
    if lo > 0:
        left = lo - 1 + (threshold - values[lo - 1]) / max(values[lo] - values[lo - 1], 1e-8)
    if hi + 1 < len(values):
        right = hi + (values[hi] - threshold) / max(values[hi] - values[hi + 1], 1e-8)
    return left, right


def body_geometry(prob):
    """prob: (3, 128, 128) background/body/lead. Returns body ends and diameter
    in canvas pixels plus mm sizes, or None if there is no clear single body."""
    body = prob[1]
    n, labels, stats, _ = cv2.connectedComponentsWithStats((body >= .5).astype(np.uint8))
    if n < 2:
        return None
    k = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
    comp = labels == k
    if comp.sum() < 6 or comp.sum() < .7 * (body >= .5).sum():
        return None
    ys, xs = np.nonzero(comp)
    if min(xs.min(), ys.min()) < 1 or max(xs.max(), ys.max()) > MASK_PX - 2:
        return None
    support = cv2.dilate(comp.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
    w = (body * support).ravel()
    yy, xx = np.mgrid[:MASK_PX, :MASK_PX]
    pts = np.stack([xx.ravel(), yy.ravel()], 1).astype(np.float64)
    centre = np.average(pts, axis=0, weights=w)
    d = pts - centre
    cov = (d * w[:, None]).T @ d / w.sum()
    eig, basis = np.linalg.eigh(cov)
    axis = basis[:, -1]
    if eig[-1] < 1.5 * eig[0]:
        return None
    perp = np.array([-axis[1], axis[0]])
    t, s = (np.stack([xs, ys], 1) - centre) @ axis, (np.stack([xs, ys], 1) - centre) @ perp
    dt = .25
    ts = np.arange(np.floor(t.min()) - 2, np.ceil(t.max()) + 2, dt)
    ss = np.arange(np.floor(s.min()) - 2, np.ceil(s.max()) + 2, dt)
    grid = centre + ts[:, None, None] * axis + ss[None, :, None] * perp
    m = cv2.remap(body * support, grid[..., 0].astype(np.float32), grid[..., 1].astype(np.float32), cv2.INTER_LINEAR)
    ends = _crossings(m.max(1))
    if ends is None:
        return None
    t0, t1 = (ts[0] + dt * e for e in ends)
    widths = [(b[1] - b[0]) * dt for row in m[(ts > t0 + .1 * (t1 - t0)) & (ts < t1 - .1 * (t1 - t0))]
              if (b := _crossings(row)) is not None]
    if len(widths) < 3:
        return None
    diameter = float(np.percentile(widths, 80))           # the end caps carry the nominal diameter
    to_canvas = lambda p: p * SCALE + (SCALE - 1) / 2
    p0, p1 = to_canvas(centre + t0 * axis), to_canvas(centre + t1 * axis)
    return {"p0": p0, "p1": p1, "diameter_px": diameter * SCALE,
            "length_mm": (t1 - t0) * SCALE / PX_PER_MM, "diameter_mm": diameter * SCALE / PX_PER_MM,
            "quality": float(body[comp].mean())}
