"""Cut a straightened strip along a resistor body out of the native camera
frame, white-balanced against the checkerboard. Shared by training and the
runtime; no torch."""
import cv2
import numpy as np

STRIP_H, STRIP_W = 32, 128
EXTEND = 0.08          # strip runs this fraction of the body length past each end
ACROSS = 0.65          # half-height of the strip, in body diameters


def white_point(canvas_bgr):
    """Board white per channel: the checkerboard is half white squares."""
    return np.maximum(np.percentile(canvas_bgr.reshape(-1, 3), 90, axis=0), 20.0).astype(np.float32)


def strip_grid(p0, p1, diameter):
    """(STRIP_H, STRIP_W, 2) sample points in the same units as p0/p1/diameter."""
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    axis = p1 - p0
    length = np.linalg.norm(axis)
    axis /= max(length, 1e-9)
    perp = np.array([-axis[1], axis[0]])
    t = np.linspace(-EXTEND, 1 + EXTEND, STRIP_W) * length
    s = np.linspace(-ACROSS, ACROSS, STRIP_H) * diameter
    return p0 + t[None, :, None] * axis + s[:, None, None] * perp


def extract(frame_bgr, canvas_to_frame, p0, p1, diameter, white):
    """Strip (STRIP_H, STRIP_W, 3) float32 in [0, ~1.3] from canvas-coordinate
    body ends p0, p1 and diameter (canvas px), sampled in the native frame."""
    grid = strip_grid(p0, p1, diameter)
    pts = cv2.perspectiveTransform(grid.reshape(1, -1, 2), canvas_to_frame)[0].reshape(STRIP_H, STRIP_W, 2)
    # Average over a small footprint so the strip neither aliases nor blurs bands.
    step = np.linalg.norm(pts[0, -1] - pts[0, 0]) / STRIP_W
    src = frame_bgr if step < 1.5 else cv2.GaussianBlur(frame_bgr, (0, 0), 0.4 * step)
    strip = cv2.remap(src, pts[..., 0].astype(np.float32), pts[..., 1].astype(np.float32),
                      cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return np.clip(strip.astype(np.float32) / white, 0, 1.3)
