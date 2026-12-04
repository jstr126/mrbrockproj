"""Synthetic parts seen from above, in their own frame (x along the axis).

Every sprite is (bgr float32, alpha, parts, info) at SPRITE_RES px/mm, where
parts is (H, W, 2) coverage of (body, lead) for resistors and zeros for other
parts, and info holds the labels plus the body's end points in sprite pixels.
"""
import colorsys

import cv2
import numpy as np

from .catalog import BODIES, C, COLOURS, NONE, POWER_SIZES, SLOTS, valid_codes

SPRITE_RES = 40.0          # px/mm: bands stay crisp before the camera blurs them
MARGIN_MM = 1.0
LEAD_RGB = (176, 176, 180)


def _jitter_rgb(rng, rgb, hue=0.02, sat=(0.8, 1.15), val=(0.82, 1.12)):
    """Printing and photo variation of a paint colour."""
    h, s, v = colorsys.rgb_to_hsv(*(np.asarray(rgb) / 255.0))
    h = (h + rng.uniform(-hue, hue)) % 1.0
    s = np.clip(s * rng.uniform(*sat), 0, 1)
    v = np.clip(v * rng.uniform(*val), 0, 1)
    return np.array(colorsys.hsv_to_rgb(h, s, v)[::-1], np.float32) * 255   # BGR


def _light(rng):
    d = np.array([rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6), 1.0])
    return d / np.linalg.norm(d)


def _shade_revolution(rng, xs, ys, r, colour_cols, gloss, metallic_cols=None):
    """Shade a surface of revolution with radius profile r(x) (mm) seen from above.
    colour_cols: (W, 3) BGR per column. Returns bgr, mask."""
    X, Y = np.meshgrid(xs, ys)
    R = np.broadcast_to(r[None, :], X.shape)
    mask = (np.abs(Y) <= R) & (R > 0)
    ny = np.clip(Y / np.where(R > 0, R, 1), -1, 1)
    nz = np.sqrt(1 - ny ** 2)
    nx = np.broadcast_to(-np.gradient(r, xs)[None, :], X.shape)
    n = np.stack([nx, ny, nz], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9
    L = _light(rng)
    diffuse = np.clip(n @ L, 0, 1)
    half = L + np.array([0, 0, 1.0])
    half /= np.linalg.norm(half)
    spec = np.clip(n @ half, 0, 1) ** rng.uniform(20, 60)
    ambient = rng.uniform(0.35, 0.55)
    shade = ambient + (1 - ambient) * diffuse
    ks = np.full(len(xs), gloss, np.float32)
    if metallic_cols is not None:
        ks = np.where(metallic_cols, 0.9, ks)
    bgr = colour_cols[None, :, :] * shade[..., None] + (255 * ks[None, :] * spec)[..., None]
    return bgr.astype(np.float32), mask


def _axis(length_mm, width_mm):
    xs = (np.arange(int((length_mm + 2 * MARGIN_MM) * SPRITE_RES)) + 0.5) / SPRITE_RES - MARGIN_MM
    ys = (np.arange(int((width_mm + 2 * MARGIN_MM) * SPRITE_RES)) + 0.5) / SPRITE_RES - width_mm / 2 - MARGIN_MM
    return xs, ys


def _band_layout(rng, bands, L):
    """Band centres and widths along a body of length L (fractions of L)."""
    if bands == 4:
        centres = [0.21, 0.335, 0.46, 0.79]
        width = 0.085
    else:
        centres = [0.19, 0.30, 0.41, 0.52, 0.81]
        width = 0.07
    shift = rng.uniform(-0.025, 0.025)
    step = rng.uniform(0.92, 1.08)
    centres = [0.5 + (c - 0.5) * step + shift for c in centres]
    widths = [width * rng.uniform(0.85, 1.15)] * bands
    if rng.uniform() < 0.3:
        widths[-1] *= 1.3                     # tolerance band often printed wider
    return [(c * L, w * L) for c, w in zip(centres, widths)]


def pick_code(rng):
    codes = valid_codes()
    p = np.array([q for _, q in codes])
    slots = codes[rng.choice(len(codes), p=p / p.sum())][0]
    return list(slots)


def resistor(rng, slots=None, power=None):
    """A resistor lying flat. slots: 5 colour classes (NONE in slot 5 for 4 bands)."""
    slots = pick_code(rng) if slots is None else slots
    bands = 4 if slots[-1] == NONE else 5
    bodies = [b for b in BODIES if b["bands"] == bands]
    body = bodies[rng.choice(len(bodies), p=np.array([b["p"] for b in bodies]) / sum(b["p"] for b in bodies))]
    power = POWER_SIZES[rng.choice(len(POWER_SIZES), p=[0.12, 0.5, 0.2, 0.12, 0.06])] if power is None else power
    L0, D0 = power["body_mm"]
    L, D = L0 * rng.uniform(0.93, 1.07), D0 * rng.uniform(0.92, 1.08)
    lead_d = rng.uniform(0.45, 0.8) * (1.3 if power["watts"] >= 1 else 1.0)
    leads = rng.uniform(0.3, 1.0, 2) * rng.uniform(4, 22, 2)
    total = leads[0] + L + leads[1]
    xs, ys = _axis(total, D * 1.05)
    x = xs - leads[0]                               # body from x=0 to x=L

    # Dog-bone body: end caps a little wider than the middle, rounded ends.
    waist = rng.uniform(0.84, 0.94) if bands == 4 else rng.uniform(0.9, 0.97)
    cap = rng.uniform(0.16, 0.24) * L
    edge = np.clip(np.minimum(x, L - x), 0, None)
    taper = 0.5 + 0.5 * np.cos(np.clip((edge - cap) / (0.12 * L), 0, 1) * np.pi)
    r = D / 2 * (waist + (1 - waist) * np.clip(np.where(edge < cap, 1, taper), 0, 1))
    r = np.where((x >= 0) & (x <= L), r * np.sqrt(np.clip(edge / (0.22 * D), 0, 1)) ** 0.5, 0)
    in_body = r > 0
    r_lead = np.where((x < 0) | (x > L), lead_d / 2, 0)
    r = np.maximum(r, np.where((x > -leads[0]) & (x < L + leads[1]), r_lead, 0))

    base = _jitter_rgb(rng, body["rgb"], hue=0.015, sat=(0.85, 1.1), val=(0.9, 1.08))
    cols = np.broadcast_to(base, (len(xs), 3)).copy()
    cols *= rng.uniform(0.97, 1.03, (len(xs), 1)).astype(np.float32)
    metallic = np.zeros(len(xs), bool)
    for slot, (c, w) in zip([s for s in slots if s != NONE], _band_layout(rng, bands, L)):
        sel = in_body & (np.abs(x - c) <= w / 2)
        cols[sel] = _jitter_rgb(rng, COLOURS[slot]["rgb"])
        metallic |= sel & bool(COLOURS[slot].get("metallic"))
    lead_cols = _jitter_rgb(rng, LEAD_RGB, hue=0.0, sat=(0.5, 1.0), val=(0.75, 1.1))
    cols[~in_body] = lead_cols
    metallic |= ~in_body
    bgr, mask = _shade_revolution(rng, xs, ys, r, cols, gloss=rng.uniform(0.15, 0.45), metallic_cols=metallic)

    body_cols = np.broadcast_to(in_body[None, :], mask.shape)
    parts = np.stack([mask & body_cols, mask & ~body_cols], -1).astype(np.float32)
    x0 = (leads[0] + MARGIN_MM) * SPRITE_RES
    yc = len(ys) / 2
    info = {"is_resistor": 1, "kind": body["name"], "slots": list(slots),
            "body_length_mm": L, "body_diameter_mm": D, "power": power["name"],
            "body_px": np.array([[x0, yc], [x0 + L * SPRITE_RES, yc]])}
    return bgr, mask.astype(np.float32), parts, info


# --- Look-alikes ------------------------------------------------------------

def _axial(rng, L, D, colour_fn, profile=None, gloss=0.4, lead_d=0.6, metallic=None):
    leads = rng.uniform(0.3, 1.0, 2) * rng.uniform(4, 22, 2)
    xs, ys = _axis(leads[0] + L + leads[1], D * 1.2)
    x = xs - leads[0]
    in_body = (x >= 0) & (x <= L)
    r = np.where(in_body, D / 2 * (profile(x / L) if profile else 1.0), 0)
    edge = np.clip(np.minimum(x, L - x), 0, None)
    r = r * np.sqrt(np.clip(edge / (0.15 * D), 0, 1)) ** 0.5
    r = np.maximum(r, np.where(~in_body, lead_d / 2, 0))
    cols = np.empty((len(xs), 3), np.float32)
    cols[in_body] = colour_fn(x[in_body])
    cols[~in_body] = _jitter_rgb(rng, LEAD_RGB, hue=0, sat=(0.5, 1), val=(0.75, 1.1))
    met = ~in_body if metallic is None else (~in_body | metallic(x))
    bgr, mask = _shade_revolution(rng, xs, ys, r, cols, gloss, met)
    return bgr, mask.astype(np.float32)


def _radial(rng, body_bgr, body_mask, lead_d=0.6):
    """Two parallel leads leaving one side of a body drawn at the sprite's left."""
    h, w = body_mask.shape
    lead_len = rng.uniform(5, 20)
    W = w + int(lead_len * SPRITE_RES)
    bgr = np.zeros((h, W, 3), np.float32)
    mask = np.zeros((h, W), np.float32)
    bgr[:, :w], mask[:, :w] = body_bgr, body_mask
    colour = _jitter_rgb(rng, LEAD_RGB, hue=0, sat=(0.5, 1), val=(0.75, 1.1))
    spread = rng.uniform(0.2, 0.35) * h
    for yc in (h / 2 - spread, h / 2 + spread):
        y0, y1 = int(yc - lead_d * SPRITE_RES / 2), int(yc + lead_d * SPRITE_RES / 2)
        sel = mask[y0:y1, int(w * 0.6):] < 0.5
        bgr[y0:y1, int(w * 0.6):][sel] = colour * rng.uniform(0.8, 1.1)
        mask[y0:y1, int(w * 0.6):][sel] = 1
    return bgr, mask


def look_alike(rng):
    kind = rng.choice(["ceramic disc capacitor", "electrolytic capacitor", "glass diode", "rectifier diode",
                       "axial inductor", "LED", "film capacitor", "wire offcut"],
                      p=[0.12, 0.12, 0.17, 0.14, 0.17, 0.1, 0.1, 0.08])
    if kind == "glass diode":
        L, D = rng.uniform(3.2, 4.2), rng.uniform(1.6, 2.0)
        glass = _jitter_rgb(rng, (205, 120, 50), hue=0.03)
        band = rng.uniform(0.08, 0.2) * L
        bgr, mask = _axial(rng, L, D, lambda x: np.where(x[:, None] < band, np.float32([30, 30, 30]), glass),
                           gloss=0.8)
    elif kind == "rectifier diode":
        L, D = rng.uniform(4.5, 9), rng.uniform(2.5, 5)
        band = rng.uniform(0.1, 0.2) * L
        stripe = _jitter_rgb(rng, (190, 190, 195), hue=0)
        bgr, mask = _axial(rng, L, D, lambda x: np.where(x[:, None] < band, stripe, np.float32([28, 28, 30])),
                           gloss=0.25, lead_d=rng.uniform(0.7, 1.1))
    elif kind == "axial inductor":
        L, D = rng.uniform(6, 11), rng.uniform(2.8, 4.5)
        body = _jitter_rgb(rng, [(70, 140, 90), (60, 110, 170)][rng.integers(2)])
        n = int(rng.integers(3, 5))
        colours = [_jitter_rgb(rng, COLOURS[rng.integers(len(COLOURS))]["rgb"]) for _ in range(n)]
        centres = np.linspace(0.25, 0.75, n) * L
        def paint(x):
            out = np.broadcast_to(body, (len(x), 3)).copy()
            for c, col in zip(centres, colours):
                out[np.abs(x - c) < 0.05 * L] = col
            return out
        bgr, mask = _axial(rng, L, D, paint, profile=lambda u: 0.8 + 0.2 * np.sin(np.pi * u), gloss=0.35)
    elif kind == "electrolytic capacitor":
        L, D = rng.uniform(7, 13), rng.uniform(4.5, 8)
        sleeve = _jitter_rgb(rng, [(40, 60, 150), (25, 25, 30), (40, 110, 60)][rng.integers(3)])
        stripe = _jitter_rgb(rng, (190, 200, 210), hue=0)
        xs, ys = _axis(L, D)
        cols = np.broadcast_to(sleeve, (len(xs), 3)).copy()
        r = np.where((xs >= 0) & (xs <= L), D / 2, 0)
        body, m = _shade_revolution(rng, xs, ys, r, cols, 0.3)
        y = ys[:, None]
        sel = m & (y > D * rng.uniform(0.1, 0.25)) & (y < D * 0.45)
        body[sel] = stripe * rng.uniform(0.7, 1.0)
        bgr, mask = _radial(rng, body, m.astype(np.float32))
    elif kind == "ceramic disc capacitor":
        d = rng.uniform(4, 8)
        n = int((d + 2 * MARGIN_MM) * SPRITE_RES)
        yy, xx = (np.mgrid[0:n, 0:n] + 0.5) / SPRITE_RES - d / 2 - MARGIN_MM
        m = (np.hypot(xx, yy) <= d / 2).astype(np.float32)
        colour = _jitter_rgb(rng, [(220, 130, 40), (240, 200, 60), (60, 90, 190)][rng.integers(3)])
        shade = 0.75 + 0.25 * np.sqrt(np.clip(1 - (np.hypot(xx, yy) / (d / 2)) ** 2, 0, 1))
        bgr, mask = _radial(rng, (colour * shade[..., None]).astype(np.float32), m)
    elif kind == "film capacitor":
        L, D = rng.uniform(6, 13), rng.uniform(3, 6)
        xs, ys = _axis(L, D)
        m = ((xs[None, :] >= 0) & (xs[None, :] <= L) & (np.abs(ys[:, None]) <= D / 2)).astype(np.float32)
        colour = _jitter_rgb(rng, [(230, 200, 50), (200, 50, 40), (60, 120, 70), (60, 90, 200)][rng.integers(4)])
        shade = 0.85 + 0.15 * np.cos(np.clip(ys / (D / 2), -1, 1) * np.pi / 2)
        bgr = np.broadcast_to(colour, (*m.shape, 3)) * shade[:, None, None]
        bgr, mask = _radial(rng, bgr.astype(np.float32), m)
    elif kind == "LED":
        L, D = rng.uniform(7, 9), rng.choice([3.0, 5.0])
        colour = _jitter_rgb(rng, [(230, 40, 40), (60, 200, 70), (240, 210, 60), (230, 230, 235)][rng.integers(4)])
        xs, ys = _axis(L, D * 1.15)
        u = np.clip(xs / L, 0, 1)
        r = np.where((xs >= 0) & (xs <= L), D / 2 * np.where(u < 0.4, np.sqrt(np.clip(u / 0.4, 0, 1)), 1), 0)
        r = np.where((xs > 0.93 * L) & (xs <= L), D * 0.575, r)
        body, m = _shade_revolution(rng, xs, ys, r, np.broadcast_to(colour, (len(xs), 3)).copy(), 0.8)
        bgr, mask = _radial(rng, body, m.astype(np.float32))
    else:                                       # wire offcut, bare or insulated
        L = rng.uniform(6, 25)
        insulated = rng.uniform() < 0.5
        colour = _jitter_rgb(rng, COLOURS[rng.integers(10)]["rgb"]) if insulated else _jitter_rgb(rng, LEAD_RGB, hue=0)
        bgr, mask = _axial(rng, L, rng.uniform(0.6, 1.6) if insulated else rng.uniform(0.5, 0.9),
                           lambda x: np.broadcast_to(colour, (len(x), 3)), gloss=0.6 if not insulated else 0.3,
                           lead_d=0.0)
    parts = np.zeros((*mask.shape, 2), np.float32)
    info = {"is_resistor": 0, "kind": kind, "slots": [NONE] * SLOTS, "body_length_mm": 0.0,
            "body_diameter_mm": 0.0, "power": "", "body_px": None}
    return bgr, mask, parts, info


def any_part(rng, p_resistor=0.72, p_empty=0.03):
    u = rng.uniform()
    if u < p_empty:
        return None                                  # empty board
    return resistor(rng) if u < p_empty + p_resistor else look_alike(rng)
