"""Everything the reader and sorter know about through-hole resistors: band
colours, the E-series, valid codes, body sizes per power rating, look-alike
parts and the sorting rules. The single source of truth; no torch.

    python -m resistor_reader.catalog          # print a summary
"""
import math
from functools import lru_cache

# Band colours in class order (the order is baked into the trained band model).
# digit: significant figure; mult: multiplier exponent (10**mult);
# tol: tolerance in percent; rgb: a typical printed colour as photographed.
COLOURS = [
    {"name": "black",  "digit": 0,    "mult": 0,  "tol": None, "rgb": (28, 28, 30)},
    {"name": "brown",  "digit": 1,    "mult": 1,  "tol": 1.0,  "rgb": (122, 64, 36)},
    {"name": "red",    "digit": 2,    "mult": 2,  "tol": 2.0,  "rgb": (205, 38, 36)},
    {"name": "orange", "digit": 3,    "mult": 3,  "tol": None, "rgb": (240, 125, 30)},
    {"name": "yellow", "digit": 4,    "mult": 4,  "tol": None, "rgb": (238, 205, 40)},
    {"name": "green",  "digit": 5,    "mult": 5,  "tol": 0.5,  "rgb": (40, 150, 70)},
    {"name": "blue",   "digit": 6,    "mult": 6,  "tol": 0.25, "rgb": (40, 80, 200)},
    {"name": "violet", "digit": 7,    "mult": 7,  "tol": 0.1,  "rgb": (138, 62, 170)},
    {"name": "grey",   "digit": 8,    "mult": 8,  "tol": 0.05, "rgb": (130, 130, 132)},
    {"name": "white",  "digit": 9,    "mult": 9,  "tol": None, "rgb": (238, 238, 234)},
    {"name": "gold",   "digit": None, "mult": -1, "tol": 5.0,  "rgb": (196, 156, 64), "metallic": True},
    {"name": "silver", "digit": None, "mult": -2, "tol": 10.0, "rgb": (188, 190, 196), "metallic": True},
]
COLOUR_NAMES = [c["name"] for c in COLOURS]
NONE = len(COLOURS)                  # class index for "no band in this slot" (4-band resistors)
BAND_CLASSES = COLOUR_NAMES + ["none"]
SLOTS = 5                            # band slots in reading order; a 4-band code leaves slot 5 empty
C = {c["name"]: i for i, c in enumerate(COLOURS)}

E12 = [10, 12, 15, 18, 22, 27, 33, 39, 47, 56, 68, 82]
E24 = [10, 11, 12, 13, 15, 16, 18, 20, 22, 24, 27, 30, 33, 36, 39, 43, 47, 51, 56, 62, 68, 75, 82, 91]
E96 = [100, 102, 105, 107, 110, 113, 115, 118, 121, 124, 127, 130, 133, 137, 140, 143, 147, 150, 154,
       158, 162, 165, 169, 174, 178, 182, 187, 191, 196, 200, 205, 210, 215, 221, 226, 232, 237, 243,
       249, 255, 261, 267, 274, 280, 287, 294, 301, 309, 316, 324, 332, 340, 348, 357, 365, 374, 383,
       392, 402, 412, 422, 432, 442, 453, 464, 475, 487, 499, 511, 523, 536, 549, 562, 576, 590, 604,
       619, 634, 649, 665, 681, 698, 715, 732, 750, 768, 787, 806, 825, 845, 866, 887, 909, 931, 953, 976]

# Which codes exist. Values outside 1 ohm .. 10 Mohm are not stocked.
BAND_RULES = {
    4: {"mantissas": E24, "mult": ["silver", "gold", "black", "brown", "red", "orange", "yellow", "green", "blue"],
        "tol": {"gold": 0.80, "silver": 0.06, "brown": 0.10, "red": 0.04}},
    5: {"mantissas": sorted(set(E96) | {10 * m for m in E24}),
        "mult": ["silver", "gold", "black", "brown", "red", "orange", "yellow"],
        "tol": {"brown": 0.70, "red": 0.10, "green": 0.06, "blue": 0.05, "violet": 0.04, "gold": 0.05}},
}
MIN_OHMS, MAX_OHMS = 1.0, 10e6

# Body length x diameter (mm) for each power rating. Makers differ (a "mini"
# metal-film 1/2 W is the size of a carbon 1/4 W), so size gives an estimate.
POWER_SIZES = [
    {"name": "1/8 W", "watts": 0.125, "body_mm": (3.3, 1.8)},
    {"name": "1/4 W", "watts": 0.25,  "body_mm": (6.3, 2.4)},
    {"name": "1/2 W", "watts": 0.5,   "body_mm": (9.0, 3.2)},
    {"name": "1 W",   "watts": 1.0,   "body_mm": (11.5, 4.5)},
    {"name": "2 W",   "watts": 2.0,   "body_mm": (15.5, 5.0)},
]

# Body paint by construction, as photographed (RGB), with how common it is.
BODIES = [
    {"name": "carbon film (beige)", "rgb": (214, 186, 140), "p": 0.45, "bands": 4},
    {"name": "metal film (light blue)", "rgb": (104, 164, 214), "p": 0.35, "bands": 5},
    {"name": "metal film (dark blue)", "rgb": (48, 88, 170), "p": 0.10, "bands": 5},
    {"name": "metal film (green)", "rgb": (96, 156, 120), "p": 0.05, "bands": 5},
    {"name": "carbon film (tan)", "rgb": (190, 150, 105), "p": 0.05, "bands": 4},
]

# Parts that end up in the same tray and must be rejected.
NOT_RESISTORS = ["ceramic disc capacitor", "electrolytic capacitor", "glass diode", "rectifier diode",
                 "axial inductor", "LED", "film capacitor", "wire offcut", "empty board"]

SORTING_RULES = {
    "reject_bin": "REJECT: not a resistor",
    "review_bin": "REVIEW: check by hand",
    "min_resistor_conf": 0.8,
    "min_code_conf": 0.6,          # probability of the chosen code against all valid codes
    "bin_key": ["value", "tolerance"],
}

REFERENCE = {"square_mm": 6.35, "canvas_px_per_mm": 10.0, "canvas_px": 512}


def ohms(code):
    """Resistance of a band code (list of colour names in reading order)."""
    n = len(code)
    digits = code[:n - 2]
    mantissa = int("".join(str(COLOURS[C[c]]["digit"]) for c in digits))
    return mantissa * 10.0 ** COLOURS[C[code[n - 2]]]["mult"]


def format_ohms(value):
    for scale, suffix in ((1e6, "M"), (1e3, "k"), (1, "")):
        if value >= scale:
            v = value / scale
            text = f"{v:.3g}" if v < 100 else f"{v:.0f}"
            return f"{text}{suffix}Ω"
    return f"{value:.3g}Ω"


def format_code(code):
    tol = COLOURS[C[code[-1]]]["tol"]
    return f"{format_ohms(ohms(code))} ±{tol:g}%"


@lru_cache(maxsize=None)
def valid_codes():
    """Every stocked code as (slot classes tuple of length SLOTS, prior probability)."""
    out = []
    for bands, rule in BAND_RULES.items():
        n_digits = bands - 2
        combos = []
        for m in rule["mantissas"]:
            digits = [COLOUR_NAMES[int(ch)] for ch in str(m)]
            if len(digits) != n_digits:
                continue
            for mult in rule["mult"]:
                value = m * 10.0 ** COLOURS[C[mult]]["mult"]
                if MIN_OHMS <= value <= MAX_OHMS:
                    combos.append(digits + [mult])
        for tol, p_tol in rule["tol"].items():
            for combo in combos:
                slots = [C[c] for c in combo + [tol]] + [NONE] * (SLOTS - bands)
                out.append((tuple(slots), p_tol / len(combos) * (0.5 if bands == 4 else 0.5)))
    return out


def code_names(slots):
    return [COLOUR_NAMES[s] for s in slots if s != NONE]


def nearest_power(length_mm, diameter_mm):
    """Closest power-rating body by relative size, and how far off it is."""
    def dist(p):
        L, D = p["body_mm"]
        return math.hypot(math.log(length_mm / L), math.log(diameter_mm / D))
    best = min(POWER_SIZES, key=dist)
    return best, dist(best)


def summary():
    codes = valid_codes()
    return (f"{len(COLOURS)} band colours, {len(codes)} valid codes "
            f"({sum(1 for s, _ in codes if s[-1] == NONE)} four-band), "
            f"{len(POWER_SIZES)} power sizes, {len(BODIES)} body paints, {len(NOT_RESISTORS)} look-alike kinds")


if __name__ == "__main__":
    print(summary())
    example = ["yellow", "violet", "red", "gold"]
    print(" ".join(example), "->", format_code(example))
