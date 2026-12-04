"""Simulated camera frames of a part on the checkerboard, and the training
samples cut from them: rectified canvas, body/lead mask and band strip.

The camera model (tilt, Brown-Conrady lens, chromatic aberration, vignetting,
blur, noise, white balance, JPEG) follows the bolt rig's simulator, with the
camera much closer: colour bands need about 10 px/mm to be read."""
import cv2
import numpy as np

from .board import CANVAS_PX, PX_PER_MM, SQUARE_MM, rectify
from .catalog import NONE, SLOTS
from .render import SPRITE_RES, any_part
from .strip import extract, white_point

CAMERA_SIZES = [(1280, 720), (1280, 960), (1920, 1080)]
MAG = (8.0, 15.0)            # camera px per mm on the board
HEAVY_MAG = (6.5, 13.0)


def _rot(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s], [s, c]])


def random_lens(rng, W, Hh, heavy=False):
    if heavy:
        k, p = (rng.uniform(-0.15, 0.45), rng.uniform(-0.1, 0.2)), tuple(rng.normal(0, 0.004, 2))
    else:
        k_scale = 0.1 if rng.uniform() < 0.3 else 1.0
        k = (rng.uniform(-0.08, 0.30) * k_scale, rng.uniform(-0.05, 0.10) * k_scale)
        p = tuple(rng.normal(0, 0.002, 2) * k_scale)
    return {"f": W * rng.uniform(0.7, 1.3), "k": k, "p": p,
            "c": (W / 2 + rng.normal(0, 0.02 * W), Hh / 2 + rng.normal(0, 0.02 * Hh))}


def lens_to_ideal(lens, xd, yd):
    f, (k1, k2), (p1, p2), (cx, cy) = lens["f"], lens["k"], lens["p"], lens["c"]
    x, y = (xd - cx) / f, (yd - cy) / f
    r2 = x * x + y * y
    rad = 1 + k1 * r2 + k2 * r2 * r2
    xi = x * rad + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
    yi = y * rad + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
    return xi * f + cx, yi * f + cy


def ideal_to_lens(lens, pts):
    xd = pts.astype(np.float64).copy()
    with np.errstate(all="ignore"):
        for _ in range(30):
            xi, yi = lens_to_ideal(lens, xd[:, 0], xd[:, 1])
            xd += np.clip(pts - np.stack([xi, yi], 1), -50, 50)
    return xd


def apply_lens(rng, ideal, lens, W, Hh, pad, heavy=False):
    yd, xd = np.mgrid[0:Hh, 0:W].astype(np.float32)
    xi, yi = lens_to_ideal(lens, xd, yd)
    cx, cy = lens["c"]
    ca = rng.uniform(0, 0.006 if heavy else 0.003)
    out = np.empty((Hh, W, 3), np.float32)
    for ch, s in zip(range(3), (1 - ca, 1.0, 1 + ca)):
        mx = (cx + (xi - cx) * s + pad).astype(np.float32)
        my = (cy + (yi - cy) * s + pad).astype(np.float32)
        out[..., ch] = cv2.remap(ideal[..., ch], mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    r2 = ((xd - cx) ** 2 + (yd - cy) ** 2) / (0.5 * np.hypot(W, Hh)) ** 2
    out *= (1 - rng.uniform(0, 0.6 if heavy else 0.4) * r2)[..., None]
    return out, (xi, yi)


def camera_noise(rng, img, heavy=False):
    """Cheap-camera pipeline. White balance and colour casts vary a lot: the
    band colours have to be read against the board's white."""
    h, w = img.shape[:2]
    if heavy or rng.uniform() < 0.8:
        img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.8, 2.2) if heavy else rng.uniform(0.3, 1.2))
    if rng.uniform() < (0.4 if heavy else 0.2):
        n = int(rng.integers(5, 13) if heavy else rng.integers(3, 7))
        k = np.zeros((n, n), np.float32)
        k[n // 2, :] = 1 / n
        rot = cv2.getRotationMatrix2D(((n - 1) / 2, (n - 1) / 2), rng.uniform(0, 180), 1)
        k = cv2.warpAffine(k, rot, (n, n))
        img = cv2.filter2D(img, -1, k / max(k.sum(), 1e-6))
    if rng.uniform() < (0.4 if heavy else 0.25):
        s = rng.uniform(0.45, 0.8) if heavy else rng.uniform(0.6, 0.9)
        img = cv2.resize(cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA),
                         (w, h), interpolation=cv2.INTER_LINEAR)
    # Light colour temperature (warm LED .. cool daylight) and camera white balance.
    warm = rng.uniform(-0.25, 0.25) if heavy else rng.uniform(-0.15, 0.15)
    cast = np.float32([1 - warm, 1.0, 1 + warm]) * rng.uniform(0.85, 1.15, 3).astype(np.float32) \
        if heavy else np.float32([1 - warm, 1.0, 1 + warm]) * rng.uniform(0.93, 1.07, 3).astype(np.float32)
    img = img * cast * (rng.uniform(0.4, 1.35) if heavy else rng.uniform(0.7, 1.2)) + rng.uniform(-15, 15)
    img = np.clip(img, 0, 255)
    shot = rng.uniform(0.3, 1.8) if heavy else rng.uniform(0.05, 0.7)
    img = img + rng.normal(0, 1, img.shape).astype(np.float32) * np.sqrt(img * shot)
    img = img + rng.normal(0, rng.uniform(3, 12) if heavy else rng.uniform(1, 5), img.shape).astype(np.float32)
    if rng.uniform() < (0.8 if heavy else 0.5):
        sd = rng.uniform(3, 10) if heavy else rng.uniform(1, 6)
        small = rng.normal(0, sd, (h // 4, w // 4, 3)).astype(np.float32)
        img = img + cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    img = img.astype(np.float32)
    if rng.uniform() < 0.5:
        img = img + rng.uniform(0.3, 1.0) * (img - cv2.GaussianBlur(img, (0, 0), 1.0))
    img = 255 * np.clip(img / 255, 0, 1) ** (rng.uniform(0.75, 1.35) if heavy else rng.uniform(0.85, 1.2))
    q = rng.uniform(25, 60) if heavy else rng.uniform(50, 92)
    _, buf = cv2.imencode(".jpg", img.astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, int(q)])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def _checker(Hi, Wp, Hp, white, black):
    """Checkerboard drawn straight into the ideal camera image (2x2 supersampled):
    no large board-plane render, so memory stays small at any resolution."""
    ys, xs = np.mgrid[0:Hp, 0:Wp].astype(np.float32)
    acc = np.zeros((Hp, Wp), np.float32)
    for dx, dy in ((-.25, -.25), (.25, -.25), (-.25, .25), (.25, .25)):
        x, y = xs + dx, ys + dy
        w = Hi[2, 0] * x + Hi[2, 1] * y + Hi[2, 2]
        u = (Hi[0, 0] * x + Hi[0, 1] * y + Hi[0, 2]) / w
        v = (Hi[1, 0] * x + Hi[1, 1] * y + Hi[1, 2]) / w
        acc += (np.floor(u / SQUARE_MM) + np.floor(v / SQUARE_MM)) % 2
    acc *= .25
    return acc[..., None] * (white - black).astype(np.float32) + black.astype(np.float32)


def render_camera(rng, sprite_fn=any_part, heavy=False):
    """One frame. Returns (frame, H plane-mm -> ideal px, lens, info, parts in
    frame px, body ends in plane mm or None)."""
    W, Hh = CAMERA_SIZES[rng.choice(len(CAMERA_SIZES), p=[0.5, 0.2, 0.3])]
    a = rng.uniform(*(HEAVY_MAG if heavy else MAG))
    tilt = 0.18 if heavy else 0.1
    S = 40.0
    sq = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], np.float64) * S / 2
    plane_pts = sq @ _rot(rng.uniform(0, 2 * np.pi)).T + rng.uniform(-30, 30, 2)
    img_pts = (sq * a + [W / 2, Hh / 2] + rng.uniform(-0.04, 0.04, 2) * [W, Hh]
               + np.clip(rng.normal(0, tilt / 2.4 * S * a, (4, 2)), -tilt * S * a, tilt * S * a))
    H = cv2.getPerspectiveTransform(plane_pts.astype(np.float32), img_pts.astype(np.float32))
    centre_mm = cv2.perspectiveTransform(np.array([[[W / 2, Hh / 2]]], np.float64), np.linalg.inv(H))[0, 0]

    # Everything is drawn in an ideal (pinhole) image padded so lens
    # distortion has something to pull in from beyond the frame edges.
    pad = int(0.25 * max(W, Hh))
    Wp, Hp = W + 2 * pad, Hh + 2 * pad
    Hs = np.array([[1, 0, pad], [0, 1, pad], [0, 0, 1]], np.float64) @ H
    white = rng.uniform(205, 250) * rng.uniform(0.96, 1.04, 3)
    black = rng.uniform(15, 60) * rng.uniform(0.9, 1.1, 3)
    img = _checker(np.linalg.inv(Hs), Wp, Hp, white, black)
    if heavy and rng.uniform() < 0.4:                       # dust and crumbs
        for _ in range(int(rng.integers(10, 80))):
            p = tuple(int(v) for v in rng.uniform(0, [Wp, Hp]))
            cv2.circle(img, p, int(rng.uniform(.1, .4) * a), tuple(float(v) for v in rng.uniform(0, 255, 3)), -1)

    parts_ideal, body_mm = None, None
    sprite = sprite_fn(rng)
    if sprite is None:
        info = {"is_resistor": 0, "kind": "empty board", "slots": [NONE] * SLOTS, "body_length_mm": 0.0,
                "body_diameter_mm": 0.0, "power": "", "body_px": None}
    else:
        obj, alpha, parts, info = sprite
        sigma = 0.45 * SPRITE_RES / a                       # pre-filter before shrinking to camera scale
        obj, alpha, parts = (cv2.GaussianBlur(v, (0, 0), sigma) for v in (obj, alpha, parts))
        body_len = info["body_length_mm"] or obj.shape[1] / SPRITE_RES * 0.5
        room = max(0.0, min(10.0, (CANVAS_PX / PX_PER_MM) / 2 - 3 - body_len / 2))
        pos = centre_mm + rng.uniform(-room, room, 2)
        R = _rot(rng.uniform(0, 2 * np.pi)) / SPRITE_RES
        anchor = info["body_px"].mean(0) if info["body_px"] is not None else np.array(obj.shape[1::-1]) / 2
        A = np.eye(3)
        A[:2, :2], A[:2, 2] = R, pos - R @ anchor            # sprite px -> plane mm
        warp = lambda v, M: cv2.warpPerspective(v, M, (Wp, Hp), flags=cv2.INTER_LINEAR)
        obj_w, alpha_w = warp(obj, Hs @ A), warp(alpha, Hs @ A)
        if info["is_resistor"]:
            parts_ideal = warp(parts, Hs @ A)
            body_mm = info["body_px"] @ R.T + A[:2, 2]
        A_sh = A.copy()
        A_sh[:2, 2] += rng.uniform(-1, 1, 2) * rng.uniform(0.3, 1.5)
        shadow = cv2.GaussianBlur(warp(alpha, Hs @ A_sh), (0, 0), rng.uniform(0.5, 2) * a)
        img *= 1 - rng.uniform(0.2, 0.55) * shadow[..., None]
        img = img * (1 - alpha_w[..., None]) + obj_w * alpha_w[..., None]

    gx_, gy_ = np.linspace(-1, 1, Wp, dtype=np.float32), np.linspace(-1, 1, Hp, dtype=np.float32)
    amp = 0.3 if heavy else 0.12
    gx, gy = rng.uniform(-amp, amp, 2).astype(np.float32)
    light = (1 + gx * gx_[None, :] + gy * gy_[:, None])[..., None]
    if heavy and rng.uniform() < 0.4:
        poly = rng.uniform(0, [Wp, Hp], (4, 2)).astype(np.int32)
        sh = np.zeros((Hp, Wp), np.float32)
        cv2.fillPoly(sh, [poly], 1.0)
        light = light * (1 - rng.uniform(0.25, 0.55) * cv2.GaussianBlur(sh, (0, 0), 3 * a)[..., None])
    ideal = img * light
    if heavy and rng.uniform() < 0.4:                       # specular glare
        blob = np.zeros((Hp, Wp), np.float32)
        centre = tuple(int(v) for v in rng.uniform([0, 0], [Wp, Hp]))
        axes = tuple(int(v) for v in rng.uniform(20, 0.25 * W, 2))
        cv2.ellipse(blob, centre, axes, rng.uniform(0, 180), 0, 360, 1.0, -1)
        ideal += rng.uniform(60, 180) * cv2.GaussianBlur(blob, (0, 0), axes[0] / 2 + 1)[..., None]

    lens = random_lens(rng, W, Hh, heavy)
    cam, (xi, yi) = apply_lens(rng, ideal, lens, W, Hh, pad, heavy)
    cam = camera_noise(rng, cam, heavy)
    parts_cam = np.zeros((Hh, W, 2), np.float32)
    if parts_ideal is not None:
        parts_cam = cv2.remap(parts_ideal, (xi + pad).astype(np.float32), (yi + pad).astype(np.float32),
                              cv2.INTER_LINEAR)
    return cam, H, lens, info, parts_cam, body_mm


def fit_board(rng, cam, H, lens, heavy=False):
    """Homography fitted to a patch of noisy, lens-distorted checker corners,
    the way real frames are rectified."""
    h, w = cam.shape[:2]
    ci = lens_to_ideal(lens, np.float64(w / 2), np.float64(h / 2))
    c = cv2.perspectiveTransform(np.array([[ci]], np.float64), np.linalg.inv(H))[0, 0]
    base = np.round(c / SQUARE_MM)
    for _ in range(10):
        nx, ny = rng.integers(5, 12, 2)
        ox, oy = rng.integers(-9, 4, 2)
        jj, ii = np.meshgrid(np.arange(nx) + ox + base[0], np.arange(ny) + oy + base[1])
        plane = np.stack([jj.ravel(), ii.ravel()], 1) * SQUARE_MM
        ideal = cv2.perspectiveTransform(plane[None], H)[0]
        pts = ideal_to_lens(lens, ideal) + rng.normal(0, 0.6 if heavy else 0.3, ideal.shape)
        inside = ((pts >= 0) & (pts < [w, h])).all(1)
        if inside.sum() >= 25:
            break
    if inside.sum() < 4:
        return H
    Hfit, _ = cv2.findHomography(plane[inside].astype(np.float32), pts[inside].astype(np.float32))
    return H if Hfit is None else Hfit


def make_sample(rng, heavy=False, sprite_fn=any_part, jitter=True):
    """(canvas, mask 256x256 {0 bg, 1 body, 2 lead}, strip or None, info, frame)."""
    cam, H, lens, info, parts_cam, body_mm = render_camera(rng, sprite_fn, heavy)
    canvas, matrix = rectify(cam, fit_board(rng, cam, H, lens, heavy), return_matrix=True)
    parts = cv2.warpPerspective(parts_cam, matrix, (CANVAS_PX, CANVAS_PX),
                                flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    parts = cv2.resize(parts, (256, 256), interpolation=cv2.INTER_AREA)
    mask = np.dstack([np.clip(1 - parts.sum(2), 0, 1), parts]).argmax(2).astype(np.uint8)
    strip = None
    if body_mm is not None:
        # Where the body ends really are in the frame, seen in canvas pixels.
        ends_cam = ideal_to_lens(lens, cv2.perspectiveTransform(body_mm[None], H)[0])
        ends = cv2.perspectiveTransform(ends_cam[None], np.linalg.inv(matrix))[0]
        diameter = info["body_diameter_mm"] * PX_PER_MM
        if jitter:                                  # as large as the runtime's outline errors
            axis = (ends[1] - ends[0]) / np.linalg.norm(ends[1] - ends[0])
            perp = np.array([-axis[1], axis[0]])
            ends = ends + rng.normal(0, 0.25 * PX_PER_MM, (2, 1)) * axis + rng.normal(0, 0.12 * PX_PER_MM, (2, 1)) * perp
            diameter *= rng.uniform(0.88, 1.12)
        if rng.uniform() < 0.5:                     # either end may come first
            ends = ends[::-1]
        strip = extract(cam, matrix, ends[0], ends[1], diameter, white_point(canvas))
    return canvas, mask, strip, info, cam
