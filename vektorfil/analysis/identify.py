"""Identify the approximation family of a ladder from its lossless response.

The forward designer knows the approximation because it chose it.  Reverse verification
only sees the component values.  This module fits the normalised (3 dB-reference)
all-pole response to the three all-pole families -- Butterworth, Chebyshev and
Bessel -- and reports the best candidate plus a confidence decision.

Only the all-pole families are classified here.  Elliptic ladders keep their elliptic
topology (finite transmission zeros) and are handled by the caller.  The caller should
pass a ladder with Q removed and a ReverseReport computed for that same lossless
ladder, because component Q is a simulation parameter, not part of the specification
that the circuit was synthesised for.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.signal import find_peaks

from vektorfil.synth import approx

X_GRID = np.geomspace(0.05, 3.0, 400)
_CHEB_MIN_RIPPLE = 0.001       # below this a Chebyshev is indistinguishable from Butterworth
_CHEB_MAX_RIPPLE = 3.0
_BESSEL_CACHE: dict[int, np.ndarray] = {}


@dataclass
class ApproximationMatch:
    """Result of an approximation-family fit.

    ``best`` is the lowest-error candidate, ``chosen`` is the shape to keep/use after
    the confidence rule, and ``uncertain`` is true when another candidate was better but
    not decisively so.  ``errors`` holds the RMS response errors in dB.
    """
    best: str | None
    chosen: str
    changed: bool
    uncertain: bool
    errors: dict[str, float] = field(default_factory=dict)
    chebyshev_ripple: float | None = None


def _base_shape(text: str) -> str:
    suffix = ", singly terminated"
    return text[:-len(suffix)] if text.endswith(suffix) else text


def _tn(order: int, x: np.ndarray) -> np.ndarray:
    """Chebyshev polynomial T_N(x) for positive x (real-axis form)."""
    x = np.asarray(x, dtype=float)
    out = np.empty_like(x)
    inside = np.abs(x) <= 1.0
    out[inside] = np.cos(order * np.arccos(np.clip(x[inside], -1.0, 1.0)))
    out[~inside] = np.cosh(order * np.arccosh(np.maximum(x[~inside], 1.0)))
    return out


def _chebyshev_curve(order: int, ripple_db: float, x: np.ndarray) -> np.ndarray:
    """Lossless Chebyshev attenuation normalised to 3.0103 dB at x = 1."""
    eps = math.sqrt(10.0 ** (ripple_db / 10.0) - 1.0) if ripple_db > 0 else 0.0
    if eps <= 0:
        return np.full_like(x, np.inf, dtype=float)
    if eps < 1.0:
        w3 = math.cosh(math.acosh(1.0 / eps) / order)
    else:                       # not expected in the GUI's 0.0001..3 dB range
        w3 = math.cos(math.acos(1.0 / eps) / order)
    return 10.0 * np.log10(1.0 + (eps * _tn(order, w3 * np.asarray(x)))**2)


def _butterworth_curve(order: int, x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return 10.0 * np.log10(1.0 + x**(2 * order))


def _bessel_curve(order: int) -> np.ndarray:
    """Bessel attenuation at X_GRID, normalised to 3.0103 dB at w = 1 (as the designer)."""
    curve = _BESSEL_CACHE.get(order)
    if curve is None:
        proto = approx.bessel(order)
        curve = np.array([float(proto.atten_db(float(v))) for v in X_GRID])
        _BESSEL_CACHE[order] = curve
    return curve


_RIPPLE_PROMINENCE = 1e-6
_RIPPLE_SEARCH_POINTS = 4000


def _passband_ranges(ftype: str, f3) -> list[tuple[float, float]]:
    if not f3:
        return []
    if ftype == "Lowpass":
        return [(f3[0] * 1e-4, f3[0])]
    if ftype == "Highpass":
        return [(f3[0], f3[0] * 1e4)]
    if len(f3) < 2:
        return []
    lo, hi = f3[0], f3[1]
    if ftype == "Bandpass":
        return [(lo, hi)]
    if ftype == "Bandstop":
        return [(lo * 1e-4, lo), (hi, hi * 1e4)]
    return []


def measure_passband_ripple(lad, report, ftype: str, points: int = _RIPPLE_SEARCH_POINTS):
    """Measure the largest passband ripple peak of a lossless response.

    For a Chebyshev or elliptic prototype the passband is equiripple, so the
    largest local maximum of the attenuation below 3 dB is the ripple amplitude.
    This is a direct measurement of the current circuit and, unlike fitting an
    ideal shape, does not depend on a guessed edge frequency.  Butterworth and
    Bessel responses have no such local maximum and return ``None``.
    """
    if report is None or report.f3db is None or report.peak_db is None:
        return None
    f3 = report.f3db if isinstance(report.f3db, (tuple, list)) else (report.f3db,)
    ranges = _passband_ranges(ftype, f3)
    if not ranges:
        return None
    peak_values = []
    for lo, hi in ranges:
        if not (hi > lo > 0):
            continue
        f = np.geomspace(lo, hi, points)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            s21 = lad.response(f)["s21_db"]
        att = report.peak_db - s21
        peaks, _ = find_peaks(att, prominence=_RIPPLE_PROMINENCE)
        for index in peaks:
            value = float(att[index])
            if 0.0 < value <= 3.0001:
                peak_values.append(value)
    return max(peak_values) if peak_values else None


def choose_approximation(errors: dict[str, float], current: str, min_gain: float = 0.65):
    """Decide whether another candidate is decisively better than the current one.

    Returns ``(best, chosen, uncertain)``.  A different family needs an RMS error at
    most ``min_gain`` times the current family's error; a narrower margin keeps the
    current family and marks the decision uncertain.
    """
    finite = {name: float(err) for name, err in errors.items()
              if math.isfinite(float(err))}
    if not finite:
        return None, current, True
    best = min(finite, key=finite.get)
    current_error = finite.get(current)
    if current_error is None:
        return best, current, True
    if best == current:
        return best, current, False
    if finite[best] <= min_gain * current_error:
        return best, best, False
    return best, current, True


def _fit_chebyshev(order: int, x: np.ndarray, attenuation: np.ndarray):
    def error(log_ripple: float) -> float:
        ripple = math.exp(log_ripple)
        d = attenuation - _chebyshev_curve(order, ripple, x)
        return float(np.sqrt(np.mean(d * d)))

    result = minimize_scalar(error, bounds=(math.log(_CHEB_MIN_RIPPLE), math.log(_CHEB_MAX_RIPPLE)),
                             method="bounded", options={"xatol": 1e-3})
    return math.exp(float(result.x)), float(result.fun)


def _actual_points(lad, report, ftype: str, x: np.ndarray):
    """Actual attenuation versus 3 dB-normalised frequency, both band sides included."""
    f3 = report.f3db
    branches = []
    if ftype == "Lowpass":
        branches = [f3[0] * x]
    elif ftype == "Highpass":
        branches = [f3[0] / x]
    elif ftype == "Bandpass":
        lo, hi = f3
        f0 = math.sqrt(lo * hi)
        bw = hi - lo
        with np.errstate(divide="ignore", invalid="ignore"):
            branches = [(x * bw + np.sqrt((x * bw)**2 + 4.0 * f0 * f0)) / 2.0,
                        (-x * bw + np.sqrt((x * bw)**2 + 4.0 * f0 * f0)) / 2.0]
    elif ftype == "Bandstop":
        lo, hi = f3
        f0 = math.sqrt(lo * hi)
        bw = hi - lo
        with np.errstate(divide="ignore", invalid="ignore"):
            branches = [(-bw + np.sqrt(bw * bw + 4.0 * x * x * f0 * f0)) / (2.0 * x),
                        (bw + np.sqrt(bw * bw + 4.0 * x * x * f0 * f0)) / (2.0 * x)]
    else:
        return np.empty(0), np.empty(0)
    xs, att = [], []
    for f in branches:
        f = np.asarray(f, dtype=float)
        good = np.isfinite(f) & (f > 0)
        f = f[good]
        if not len(f):
            continue
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            s21 = lad.response(f)["s21_db"]
        xs.append(x[good])
        att.append(report.peak_db - s21)
    if not xs:
        return np.empty(0), np.empty(0)
    return np.concatenate(xs), np.concatenate(att)


def match_approximation(lad, spec, report, candidates=("Butterworth", "Chebyshev", "Bessel"),
                        current: str | None = None, min_gain: float = 0.65) -> ApproximationMatch:
    """Fit candidate all-pole families to the lossless response.

    lad and report must describe the same lossless ladder (Q removed).  ``candidates``
    is the set of families compatible with the circuit topology and termination.  A
    different family is selected only when its RMS response error is at most
    ``min_gain`` times the current family's error; otherwise the current family is kept
    and the result is marked uncertain.
    """
    ftype = str(spec.ftype)
    order = int(spec.order)
    current = _base_shape(current or spec.shape)
    candidate_list = [c for c in candidates if c in ("Butterworth", "Chebyshev", "Bessel")]
    if current not in candidate_list:
        candidate_list = list(dict.fromkeys(candidate_list + [current]))
    if report is None or report.f3db is None:
        return ApproximationMatch(None, current, False, True, {}, None)

    x, att = _actual_points(lad, report, ftype, X_GRID)
    if not len(x):
        return ApproximationMatch(None, current, False, True, {}, None)

    errors: dict[str, float] = {}
    cheb_ripple = None
    if "Butterworth" in candidate_list:
        d = att - _butterworth_curve(order, x)
        errors["Butterworth"] = float(np.sqrt(np.mean(d * d)))
    if "Bessel" in candidate_list:
        d = att - np.interp(x, X_GRID, _bessel_curve(order))
        errors["Bessel"] = float(np.sqrt(np.mean(d * d)))
    if "Chebyshev" in candidate_list:
        cheb_ripple, error = _fit_chebyshev(order, x, att)
        errors["Chebyshev"] = error

    if not errors:
        return ApproximationMatch(None, current, False, True, {}, None)
    best, chosen, uncertain = choose_approximation(errors, current, min_gain=min_gain)
    return ApproximationMatch(best=best, chosen=chosen, changed=chosen != current,
                              uncertain=uncertain, errors=errors, chebyshev_ripple=cheb_ripple)
