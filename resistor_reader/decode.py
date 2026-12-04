"""Turn band-slot probabilities into the most likely stocked code. No torch."""
import numpy as np

from .catalog import NONE, SLOTS, code_names, format_code, ohms, valid_codes

PRIOR_WEIGHT = 0.3           # how much common codes are favoured over rare ones
_codes = np.array([s for s, _ in valid_codes()], np.int64)          # (N, SLOTS)
_log_prior = np.log(np.array([p for _, p in valid_codes()]))


def log_softmax(z):
    z = z - z.max(-1, keepdims=True)
    return z - np.log(np.exp(z).sum(-1, keepdims=True))


def best_code(logits):
    """logits (SLOTS, classes) -> dict with the code, its probability among all
    valid codes, the per-band colours and the runner-up."""
    logp = log_softmax(np.asarray(logits, np.float64))
    score = logp[np.arange(SLOTS), _codes].sum(1) + PRIOR_WEIGHT * _log_prior
    order = np.argsort(-score)[:2]
    p = np.exp(score - score.max())
    p /= p.sum()
    best, second = _codes[order[0]], _codes[order[1]]
    names = code_names(best)
    return {"slots": best.tolist(), "bands": names, "bands_count": int((best != NONE).sum()),
            "ohms": ohms(names), "text": format_code(names), "code_conf": float(p[order[0]]),
            "band_conf": np.exp(logp[np.arange(SLOTS), best]).tolist(),
            "alternative": format_code(code_names(second))}
