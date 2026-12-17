"""Reverse verification of a finished ladder: measure what the circuit actually does.

The forward design turns a :class:`FilterSpec` into a ladder and reports *target*
numbers (the band edges at the attenuation Aa, the 3 dB points, the stopband
attenuation, ...).  This module goes the other way.  Given the current ladder -- the
synthesised one, one with manually edited component values, or one with finite Q,
resonator branches or TEM lines -- and the original specification, it measures the
response and reports the real edges, 3 dB points, bandwidth, passband variation,
return loss and stopband attenuation.

Only the response is analysed: nothing is synthesised, re-tuned or snapped to standard
values.  All levels are referenced to the measured maximum passband transmission (the
*peak*), so the insertion loss of a lossy design does not hide its passband.  The
caller's ladder and spec are never modified.

The target values passed by the caller (typically the forward design's ``info``) are
only search hints: the reported numbers are always crossings of the actual response.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np
from scipy.optimize import brentq

if TYPE_CHECKING:
    from vektorfil.filters.design import FilterSpec
    from vektorfil.synth.network import Ladder

__all__ = ["ReverseReport", "verify", "BUTTER_3DB"]

BUTTER_3DB = 10.0 * math.log10(2.0)          # the -3.0103 dB point
_SINGLE_SUFFIX = ", singly terminated"
_EPS_DB = 1e-6                               # ignore |S21 - threshold| below this (tangencies)
_PEAK_TOL_DB = 1e-7                          # convergence tolerance of the peak iteration
_MAX_PEAK_ITER = 5
# S21 at an ideal transmission zero comes out of the ABCD arithmetic as nan/inf.
# Physically the ladder has zero transmission there, so map it to a zero magnitude.
# The small floor mirrors Ladder.response() and keeps everything finite for brentq.
_DB_FLOOR = 1e-300


@dataclass
class ReverseReport:
    """What the current ladder actually does, measured from its S-parameters."""
    aa_db: float                        # edge attenuation used to find the edges below
    peak_db: float                      # measured maximum passband S21
    edges: tuple[float, ...] | None     # crossings at peak_db - aa_db (1 for LP/HP, 2 for BP/BS)
    f3db: tuple[float, ...] | None      # crossings at peak_db - 3.0103 dB
    center: float | None                # BP/BS: from the measured edges; None for LP/HP
    bandwidth: float | None             # BP/BS: upper minus lower measured edge
    passband_min_db: float | None
    passband_max_db: float | None
    passband_variation_db: float | None  # max - min S21 inside the measured passband
    return_loss_db: float | None         # worst (minimum) return loss in the passband
    stop_freqs: tuple[float, ...] | None
    stop_atten_db: tuple[float, ...] | None  # peak_db - S21(f) at the stop frequencies
    single_terminated: str | None        # 'open' / 'short' / None

    def __post_init__(self):
        # Design files restore tuples as JSON lists; keep the public field types stable.
        for name in ("edges", "f3db", "stop_freqs", "stop_atten_db"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, tuple):
                setattr(self, name, tuple(value))


# --------------------------------------------------------------------------- little helpers

def _base_shape(shape) -> str:
    """Shape without the ', singly terminated' suffix."""
    text = str(shape).strip()
    return text[:-len(_SINGLE_SUFFIX)] if text.endswith(_SINGLE_SUFFIX) else text


def _default_aa(spec) -> float:
    """The same default as the forward design: 3.0103 dB for Butterworth/Bessel,
    the ripple for Chebyshev/Elliptic (also with the singly terminated suffix)."""
    if _base_shape(getattr(spec, "shape", "")) in ("Butterworth", "Bessel"):
        return BUTTER_3DB
    return float(spec.ripple_db)


def _as_float(value):
    return None if value is None else float(value)


def _working_ladder(lad):
    """A private copy of the ladder with float element values.

    Branches may still carry mpmath numbers when they come straight from a synthesis;
    cast them to float for the response analysis.  The copy keeps the caller's ladder
    and every branch object untouched (including any marker the GUI puts on a branch).
    """
    branches = [replace(b, L=_as_float(b.L), C=_as_float(b.C), z0=_as_float(b.z0),
                        theta=_as_float(b.theta), f_ref=_as_float(b.f_ref))
                for b in lad.branches]
    work = copy.copy(lad)
    work.branches = branches
    work.r_source = float(lad.r_source)
    work.r_load = float(lad.r_load)
    work.q_l = _as_float(lad.q_l)
    work.q_c = _as_float(lad.q_c)
    return work


def _seq(value) -> tuple[float, ...]:
    """Scalar or sequence -> tuple of floats (empty when value is None/unusable)."""
    if value is None:
        return ()
    try:
        arr = np.atleast_1d(np.asarray(value, dtype=float)).ravel()
    except (TypeError, ValueError):
        return ()
    return tuple(float(v) for v in arr)


def _scalar_hint(values, default: float) -> float:
    for v in values:
        if math.isfinite(v) and v > 0:
            return float(v)
    return float(default)


def _pair_hints(values, defaults: tuple[float, float]) -> tuple[float, float]:
    lo_d, hi_d = float(defaults[0]), float(defaults[1])
    vals = [float(v) for v in values if math.isfinite(v) and v > 0]
    if len(vals) >= 2:
        a, b = vals[0], vals[1]
        return (min(a, b), max(a, b))
    if len(vals) == 1:
        v = vals[0]
        if lo_d > 0 and hi_d > 0:
            if abs(math.log(v / lo_d)) <= abs(math.log(v / hi_d)):
                return (v, hi_d)
            return (lo_d, v)
        return (lo_d, hi_d)
    return (lo_d, hi_d)


def _derived_hints(ftype: str, fc: float, bw: float, arithmetic: bool) -> tuple[float, ...]:
    """Sensible edge hints for a spec: fc for LP/HP, the w = 1 frequencies for BP/BS."""
    if ftype in ("Lowpass", "Highpass"):
        return (fc,)
    if arithmetic and fc - bw / 2 > 0:
        return (fc - bw / 2, fc + bw / 2)
    r = math.sqrt(bw * bw + 4.0 * fc * fc)
    return ((r - bw) / 2.0, (r + bw) / 2.0)


def _grid(lo: float, hi: float, count: int) -> np.ndarray:
    """Dense frequency grid over [lo, hi]: linear, plus geometric when the span is wide.

    The linear part resolves ripples and the steep skirts; the geometric part keeps
    low decades (lowpass/bandstop passbands) and high decades (highpass) populated.
    """
    lo, hi = float(lo), float(hi)
    if not (lo > 0 and hi > lo):
        return np.empty(0)
    count = max(2, int(count))
    lin = np.linspace(lo, hi, count)
    if hi / lo > 1.5:
        geo = np.geomspace(lo, hi, count)
        return np.unique(np.concatenate((lin, geo)))
    return lin


def _s21_db(lad, f) -> np.ndarray:
    """S21 in dB, with singular points treated as zero transmission."""
    f = np.asarray(f, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        _, s21 = lad.sparams(f)
        mag = np.abs(np.asarray(s21, dtype=complex))
        mag = np.where(np.isfinite(mag), mag, 0.0)
        return 20.0 * np.log10(mag + _DB_FLOOR)


def _response_db(lad, f):
    """(S11 dB, S21 dB) over f; non-finite S21 is zero transmission as in _s21_db."""
    f = np.asarray(f, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        s11, s21 = lad.sparams(f)
        m21 = np.abs(np.asarray(s21, dtype=complex))
        m21 = np.where(np.isfinite(m21), m21, 0.0)
        s21_db = 20.0 * np.log10(m21 + _DB_FLOOR)
        m11 = np.abs(np.asarray(s11, dtype=complex))
        s11_db = 20.0 * np.log10(m11 + _DB_FLOOR)
    return s11_db, s21_db


def _hint_distance(root: float, hint: float) -> float:
    """Distance of a crossing from its hint: logarithmic (relative) when possible."""
    if hint > 0 and root > 0:
        return abs(math.log(root / hint))
    return abs(root - hint)


# --------------------------------------------------------------------------- crossings

def _transition_brackets(f: np.ndarray, h: np.ndarray, direction: str):
    """Grid brackets [a, b] where h changes sign in the requested direction.

    Values within +-eps of zero are skipped, so a Chebyshev ripple that only touches
    the threshold is not mistaken for a set of crossings.  A bracket may span a run
    of near-zero samples; its end points still have opposite signs.
    """
    signs = np.zeros(h.size, dtype=np.int8)
    signs[h > _EPS_DB] = 1
    signs[h < -_EPS_DB] = -1
    nz = np.flatnonzero(signs)
    out = []
    falling = direction == "falling"
    for a, b in zip(nz[:-1], nz[1:]):
        sa, sb = int(signs[a]), int(signs[b])
        if sa == sb:
            continue
        if falling and not (sa > 0 and sb < 0):
            continue
        if not falling and not (sa < 0 and sb > 0):
            continue
        out.append((int(a), int(b)))
    return out


def _refine_root(lad, level_db: float, fa: float, fb: float) -> float | None:
    """brentq refinement of an S21 crossing inside a bracket."""
    lo, hi = (fa, fb) if fa <= fb else (fb, fa)
    if not (lo > 0 and hi > lo):
        return None
    xtol = 1e-12 * max(abs(lo), abs(hi))

    def h(x):
        return float(_s21_db(lad, np.array([x]))[0] - level_db)

    try:
        return float(brentq(h, lo, hi, xtol=xtol, rtol=1e-14, maxiter=200))
    except (ValueError, RuntimeError, OverflowError):
        return None


def _search_edge(lad, level_db: float, hint: float, direction: str, windows):
    """Nearest crossing with the expected direction, in the windows (local first).

    Each entry of windows is ((lo, hi), grid count).  The crossing is bracketed on a
    dense grid and refined with brentq; if there is none, None is returned (the hint is
    never reported in place of a crossing).
    """
    hint = float(hint)
    for (lo, hi), count in windows:
        f = _grid(lo, hi, count)
        if f.size < 2:
            continue
        h = _s21_db(lad, f) - level_db
        brackets = _transition_brackets(f, h, direction)
        if not brackets:
            continue
        candidates = []
        for a, b in brackets:
            fa, fb = float(f[a]), float(f[b])
            ha, hb = float(h[a]), float(h[b])
            denom = hb - ha
            est = fa - ha * (fb - fa) / denom if denom != 0.0 else 0.5 * (fa + fb)
            est = min(max(est, min(fa, fb)), max(fa, fb))
            candidates.append((_hint_distance(est, hint), fa, fb))
        candidates.sort(key=lambda item: item[0])
        for _, fa, fb in candidates:
            root = _refine_root(lad, level_db, fa, fb)
            if root is not None:
                return root
    return None


def _bandstop_edges(lad, level_db, lo, hi, local_window, full_window, n_local, n_full):
    """Bandstop: make sure the edges really bound the stopband attenuation region.

    The crossings nearest the hints are used when they enclose the deepest attenuation
    point and the response between them stays below the threshold.  With loss the
    passband slope can produce extra crossings (passband ripple islands), so if that
    check fails the boundaries of the attenuated component containing the deepest point
    are used instead.  This is what makes the measured edges of a lossy bandstop bound
    the stopband rather than an inner ripple crossing.
    """
    cores = []
    for window, count in ((local_window, n_local), (full_window, n_full)):
        f = _grid(window[0], window[1], count)
        if f.size < 2:
            continue
        db = _s21_db(lad, f)
        if np.any(db - level_db < -_EPS_DB):
            cores.append((float(np.min(db)), f, db))
    if not cores:
        return None
    cores.sort(key=lambda item: item[0])
    _, core_f_grid, core_db = cores[0]
    k = int(np.argmin(core_db))
    core_freq = float(core_f_grid[k])
    if lo is not None and hi is not None and lo < hi and lo < core_freq < hi:
        ff = _grid(lo, hi, 129)
        if ff.size >= 2 and np.all(_s21_db(lad, ff) - level_db <= _EPS_DB):
            return (lo, hi)
    for _, f, db in cores:
        k = int(np.argmin(db))
        h = db - level_db
        falls = _transition_brackets(f, h, "falling")
        rises = _transition_brackets(f, h, "rising")
        left = [br for br in falls if br[1] <= k]
        right = [br for br in rises if br[0] >= k]
        if not left or not right:
            continue
        a, b = max(left, key=lambda br: br[1])
        c, d = min(right, key=lambda br: br[0])
        root_lo = _refine_root(lad, level_db, float(f[a]), float(f[b]))
        root_hi = _refine_root(lad, level_db, float(f[c]), float(f[d]))
        if root_lo is not None and root_hi is not None and root_lo < root_hi:
            return (root_lo, root_hi)
    return None


def _measure_edges(lad, level_db, ftype, hints, local_window, full_window, n_local, n_full):
    """Measured crossing(s) at one level: a 1-tuple for LP/HP, a 2-tuple for band filters.

    None means that at least one required crossing could not be found; the affected
    fields are then left None.
    """
    windows = ((local_window, n_local), (full_window, n_full))
    if ftype == "Lowpass":
        root = _search_edge(lad, level_db, hints[0], "falling", windows)
        return None if root is None else (root,)
    if ftype == "Highpass":
        root = _search_edge(lad, level_db, hints[0], "rising", windows)
        return None if root is None else (root,)
    if ftype == "Bandpass":
        lo = _search_edge(lad, level_db, hints[0], "rising", windows)
        hi = _search_edge(lad, level_db, hints[1], "falling", windows)
        if lo is None or hi is None or not (lo < hi):
            return None
        return (lo, hi)
    # Bandstop
    lo = _search_edge(lad, level_db, hints[0], "falling", windows)
    hi = _search_edge(lad, level_db, hints[1], "rising", windows)
    return _bandstop_edges(lad, level_db, lo, hi, local_window, full_window, n_local, n_full)


# --------------------------------------------------------------------------- passband

def _passband_low(fc: float, edge: float) -> float:
    """A tiny positive frequency below an LP/BS passband edge (never exactly zero)."""
    return max(min(edge * 1e-4, fc * 1e-6), 1e-15)


def _high_side_regions(edge: float, f_hi: float):
    """Measured passband above an edge: dense near the edge, plus the far high side.

    The highpass/bandstop upper passband extends to infinity; the far region matters for
    the peak (and for lossy filters) while the ripples live near the edge.
    """
    if f_hi > 4.0 * edge:
        mid = 4.0 * edge
        return [(edge, mid), (mid, f_hi)]
    return [(edge, f_hi)]


def _passband_regions(ftype: str, edges, fc: float, f_hi: float):
    if ftype == "Lowpass":
        return [(_passband_low(fc, edges[0]), edges[0])]
    if ftype == "Highpass":
        return _high_side_regions(edges[0], f_hi)
    if ftype == "Bandpass":
        return [(edges[0], edges[1])]
    # Bandstop: the measured edges bound the stopband, so the passband lies outside.
    return [(_passband_low(fc, edges[0]), edges[0])] + _high_side_regions(edges[1], f_hi)


def _passband_grid(regions, count: int) -> np.ndarray:
    parts = [_grid(lo, hi, count) for lo, hi in regions if hi > lo]
    parts = [p for p in parts if p.size]
    if not parts:
        return np.empty(0)
    return np.unique(np.concatenate(parts))


# --------------------------------------------------------------------------- main entry

def verify(lad, spec, aa_db=None, target_edges=None, target_f3db=None, target_fs=None,
           arithmetic=False, n=4000) -> ReverseReport:
    """Measure a ladder's actual filter parameters and compare them with the spec's targets.

    Parameters
    ----------
    lad : vektorfil.synth.network.Ladder
        Current ladder (element values, Q, resonator branches, TEM lines, terminations).
    spec : vektorfil.filters.design.FilterSpec
        The design's specification (type, shape, fc, bw, ripple, ...).
    aa_db : float, optional
        Edge attenuation in dB.  None uses the forward design's default rule (3.0103
        for Butterworth/Bessel, the ripple otherwise; a ', singly terminated' suffix is
        ignored).  Pass the forward ``info['aa_db']`` when the spec overrides it.
    target_edges : scalar or sequence, optional
        Expected edge frequencies (one for LP/HP, two for BP/BS), used only as search
        hints.  None derives them from the spec (fc for LP/HP; the w = 1 frequencies,
        arithmetic ``fc -+ bw/2`` when ``arithmetic`` is true, for BP/BS).
    target_f3db : scalar or sequence, optional
        Expected 3 dB points, used only as hints.  None uses target_edges (or spec.fc).
    target_fs : scalar or sequence, optional
        Stopband frequencies at which the attenuation is measured.  None leaves
        stop_freqs/stop_atten_db as None.
    arithmetic : bool
        BP/BS centre and bandwidth convention: arithmetic centre when true, geometric
        centre when false.  Bandwidth is always upper minus lower measured edge.
    n : int
        Base frequency-grid density (the default 4000 is plenty).

    Returns
    -------
    ReverseReport
        Missing crossings only clear the fields that depend on them.
    """
    ftype = str(spec.ftype)
    if ftype not in ("Lowpass", "Highpass", "Bandpass", "Bandstop"):
        raise ValueError(f"unknown filter type {ftype!r}")
    band = ftype in ("Bandpass", "Bandstop")
    fc = float(spec.fc)
    if not (math.isfinite(fc) and fc > 0):
        raise ValueError("the specification frequency must be positive")
    bw = float(spec.bw) if band else 0.0
    if band and not (math.isfinite(bw) and bw > 0):
        raise ValueError("the specification bandwidth must be positive")

    aa = _default_aa(spec) if aa_db is None else float(aa_db)
    work = _working_ladder(lad)

    # ---------------------------------------------------------------- target hints
    edge_values = _seq(target_edges)
    f3_values = _seq(target_f3db)
    fs_values = _seq(target_fs)                # kept in order; None stays None
    derived = _derived_hints(ftype, fc, bw, arithmetic)
    if band:
        edge_hints = _pair_hints(edge_values, derived)
        f3_hints = _pair_hints(f3_values, edge_hints) if f3_values else edge_hints
    else:
        edge_hints = (_scalar_hint(edge_values, derived[0]),)
        f3_hints = ((_scalar_hint(f3_values, edge_hints[0]),) if f3_values else edge_hints)
    fs_valid = [v for v in fs_values if math.isfinite(v) and v > 0]
    fs_max = max(fs_valid) if fs_valid else fc

    # ---------------------------------------------------------------- frequency geometry
    n_base = max(32, int(n))
    n_dense = max(1024, n_base)
    full, peak_windows, edge_local, f3_local = _geometry(
        ftype, fc, bw, edge_hints, f3_hints, fs_max, n_base)

    # The global grid backs up every targeted (hint-based) grid.  Hints may be stale
    # after a component edit, so the fallback has to exist even when the targeted
    # windows miss the real response.
    peak_parts = [_grid(full[0], full[1], n_base)]
    for lo, hi in peak_windows:
        peak_parts.append(_grid(lo, hi, n_dense))
    peak_grid = np.unique(np.concatenate([p for p in peak_parts if p.size]))
    if peak_grid.size == 0:
        raise ValueError("no usable frequency range for this specification")
    peak = float(np.max(_s21_db(work, peak_grid)))

    # ---------------------------------------------------------------- edges and peak
    # The passband peak and the edge level define each other (the passband ends where
    # S21 falls aa below its maximum), so iterate the peak over the measured passband
    # until it settles.  Usually one refinement is enough.
    edges = None
    pass_db = None
    for _ in range(_MAX_PEAK_ITER):
        new_edges = _measure_edges(work, peak - aa, ftype, edge_hints,
                                   edge_local, full, n_dense, n_base)
        if new_edges is None:
            break
        f_pb = _passband_grid(_passband_regions(ftype, new_edges, fc, full[1]), n_dense)
        if f_pb.size == 0:
            break
        s11_db, s21_db = _response_db(work, f_pb)
        new_peak = float(np.max(s21_db))
        edges, pass_db = new_edges, (f_pb, s11_db, s21_db)
        changed = abs(new_peak - peak) > _PEAK_TOL_DB
        peak = new_peak
        if not changed:
            break

    f3 = _measure_edges(work, peak - BUTTER_3DB, ftype, f3_hints,
                        f3_local, full, n_dense, n_base)

    # ---------------------------------------------------------------- derived numbers
    center = bandwidth = None
    if band and edges is not None:
        lo, hi = edges
        center = (lo + hi) / 2.0 if arithmetic else math.sqrt(lo * hi)
        bandwidth = hi - lo

    pass_min = pass_max = pass_var = return_loss = None
    if pass_db is not None:
        _, s11_db, s21_db = pass_db
        pass_min = float(np.min(s21_db))
        pass_max = float(np.max(s21_db))
        pass_var = pass_max - pass_min
        if not work.single_terminated:
            finite = np.isfinite(s11_db)
            if np.any(finite):
                return_loss = float(-np.max(s11_db[finite]))

    stop_freqs = stop_atten = None
    if target_fs is not None:
        stop_freqs = tuple(float(v) for v in fs_values)
        if stop_freqs:
            stop_db = _s21_db(work, np.array(stop_freqs, dtype=float))
            stop_atten = tuple(float(peak - s) for s in stop_db)
        else:
            stop_atten = ()

    return ReverseReport(
        aa_db=float(aa),
        peak_db=float(peak),
        edges=edges,
        f3db=f3,
        center=center,
        bandwidth=bandwidth,
        passband_min_db=pass_min,
        passband_max_db=pass_max,
        passband_variation_db=pass_var,
        return_loss_db=return_loss,
        stop_freqs=stop_freqs,
        stop_atten_db=stop_atten,
        single_terminated=work.single_terminated,
    )


def _geometry(ftype, fc, bw, edge_hints, f3_hints, fs_max, n_base):
    """Sweep bounds, passband-peak search regions and local search windows."""
    e_lo = float(edge_hints[0])
    e_hi = float(edge_hints[-1])
    t_lo = float(f3_hints[0])
    t_hi = float(f3_hints[-1])

    if ftype == "Lowpass":
        # 100 fc leaves room for the 3 dB point when an explicit aa well below the
        # default 3.0103 dB puts the -3 dB frequency far beyond the Aa edge.
        f_lo = max(1e-15, min(fc, e_lo, t_lo) * 1e-6)
        f_hi = max(100.0 * fc, 100.0 * e_lo, 100.0 * t_lo, 2.5 * fs_max)
        peak_hi = min(f_hi, max(fc, e_lo) * 2.0)
        full = (f_lo, f_hi)
        peak_windows = [(f_lo, peak_hi)]
        edge_local = (max(f_lo, e_lo / 4.0), min(f_hi, e_lo * 4.0))
        f3_local = (max(f_lo, t_lo / 4.0), min(f_hi, t_lo * 4.0))
    elif ftype == "Highpass":
        # The highpass passband extends to infinity; go far enough out that its peak
        # is really reached (also for low orders and lossy designs).
        f_lo = max(1e-15, min(fc, e_lo, t_lo) * 1e-3)
        f_hi = max(1000.0 * fc, 1000.0 * e_lo, 1000.0 * t_lo, 2.5 * fs_max)
        peak_lo = max(f_lo, min(fc, e_lo, t_lo) / 2.0)
        peak_hi = min(f_hi, 4.0 * max(fc, e_lo, t_lo))
        full = (f_lo, f_hi)
        peak_windows = [(peak_lo, peak_hi)]
        edge_local = (max(f_lo, e_lo / 4.0), min(f_hi, e_lo * 4.0))
        f3_local = (max(f_lo, t_lo / 4.0), min(f_hi, t_lo * 4.0))
    elif ftype == "Bandpass":
        span = max(e_hi - e_lo, bw, 1e-9 * fc)
        span3 = max(t_hi - t_lo, span)
        fs_dev = abs(fs_max - fc) if math.isfinite(fs_max) else 0.0
        span_sweep = max(4.0 * bw, 4.0 * span, 5.0 * fs_dev, 4.0 * (t_hi - t_lo))
        f_lo = max(fc * 1e-3, min(fc - span_sweep, e_lo - 2.0 * span, t_lo - 2.0 * span3))
        f_hi = max(fc + span_sweep, e_hi + 2.0 * span, t_hi + 2.0 * span3)
        full = (f_lo, f_hi)
        peak_windows = [(max(f_lo, e_lo - span), min(f_hi, e_hi + span))]
        edge_local = (max(f_lo, e_lo - 2.0 * span), min(f_hi, e_hi + 2.0 * span))
        f3_local = (max(f_lo, t_lo - 2.0 * span3), min(f_hi, t_hi + 2.0 * span3))
    else:  # Bandstop
        span = max(e_hi - e_lo, bw, 1e-9 * fc)
        span3 = max(t_hi - t_lo, span)
        f_lo = max(1e-15, min(fc, e_lo) * 1e-6)
        # As for a highpass, the upper bandstop passband extends to infinity.
        f_hi = max(1000.0 * fc, 1000.0 * e_hi, 1000.0 * t_hi, 2.5 * fs_max)
        full = (f_lo, f_hi)
        low_peak = min(f_hi, max(e_lo, t_lo) * 1.05)
        high_start = max(f_lo, min(e_hi, t_hi) / 1.05)
        high_peak = min(f_hi, 4.0 * max(e_hi, t_hi))
        peak_windows = [(f_lo, low_peak), (high_start, high_peak)]
        edge_local = (max(f_lo, e_lo - 2.0 * span), min(f_hi, e_hi + 2.0 * span))
        f3_local = (max(f_lo, t_lo - 2.0 * span3), min(f_hi, t_hi + 2.0 * span3))
    return full, peak_windows, edge_local, f3_local
