"""Tests for reverse verification: measuring a ladder's actual response.

The forward design's ``info`` values (edges, f3db, fs) are passed as search hints just
as the GUI does.  The reported numbers must be real crossings of the current circuit,
not the hints; the forward targets are only used to choose where to look.
"""
import math
from dataclasses import replace

import mpmath as mp
import numpy as np
import pytest

from vektorfil.analysis.reverse import BUTTER_3DB, ReverseReport, verify
from vektorfil.filters import FilterSpec, SYMMETRIC, design

RIPPLE = 0.1


def s21_db(lad, f):
    """S21 in dB at f, with singular points treated as zero transmission."""
    f = np.atleast_1d(np.asarray(f, dtype=float))
    with np.errstate(divide="ignore", invalid="ignore"):
        s21 = lad.sparams(f)[1]
        mag = np.abs(s21)
        mag = np.where(np.isfinite(mag), mag, 0.0)
    return 20.0 * np.log10(mag + 1e-300)


def target_edges(res):
    info = res.info
    if info.get("edges") is not None:
        return tuple(float(x) for x in info["edges"])
    return (float(res.spec.fc),)


def target_f3db(res):
    f3 = res.info["f3db"]
    if isinstance(f3, (tuple, list)):
        return tuple(float(x) for x in f3)
    return (float(f3),)


def measured(res, **kw):
    """verify() with the forward design's info as hints, like the GUI does."""
    info = res.info
    fs = info.get("fs")
    if fs is None:
        target_fs = None
    elif isinstance(fs, (tuple, list)):
        target_fs = tuple(float(x) for x in fs)
    else:
        target_fs = (float(fs),)
    return verify(res.ladder, res.spec, aa_db=info.get("aa_db"), target_edges=target_edges(res),
                  target_f3db=target_f3db(res), target_fs=target_fs,
                  arithmetic=bool(info.get("arithmetic", False)), **kw)


def cheb_worst_return_loss(ripple_db):
    """Worst return loss of an ideal lossless Chebyshev passband."""
    return -10.0 * math.log10(1.0 - 10.0 ** (-ripple_db / 10.0))


# ----------------------------------------------------------------- default attenuation

@pytest.mark.parametrize("shape,ripple,expected", [
    ("Butterworth", 0.1, BUTTER_3DB),
    ("Bessel", 0.1, BUTTER_3DB),
    ("Chebyshev", 0.2, 0.2),
    ("Elliptic", 0.2, 0.2),
    ("Butterworth, singly terminated", 0.1, BUTTER_3DB),
    ("Chebyshev, singly terminated", 0.2, 0.2),
])
def test_default_edge_attenuation_follows_the_shape(shape, ripple, expected):
    spec = FilterSpec(shape=shape, order=3, fc=100e6, ripple_db=ripple, amin_db=50)
    res = design(spec)
    rep = verify(res.ladder, spec, target_edges=(spec.fc,))          # aa_db not given
    assert rep.aa_db == pytest.approx(expected)


# ----------------------------------------------------------------- lowpass / highpass

def test_lowpass_chebyshev_parameters():
    spec = FilterSpec(shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE)
    res = design(spec)
    rep = measured(res)
    assert isinstance(rep, ReverseReport)
    assert rep.aa_db == pytest.approx(RIPPLE)
    assert rep.peak_db == pytest.approx(0.0, abs=1e-6)
    assert rep.edges == pytest.approx((spec.fc,), rel=1e-5)
    assert rep.f3db == pytest.approx(target_f3db(res), rel=1e-5)
    assert rep.center is None and rep.bandwidth is None
    assert rep.stop_freqs is None and rep.stop_atten_db is None
    assert rep.single_terminated is None
    assert rep.passband_max_db == pytest.approx(rep.peak_db, abs=1e-9)
    assert rep.passband_min_db == pytest.approx(-RIPPLE, abs=1e-5)
    assert rep.passband_variation_db == pytest.approx(RIPPLE, abs=1e-5)
    assert rep.return_loss_db == pytest.approx(cheb_worst_return_loss(RIPPLE), abs=1e-2)
    # the reported edge is a crossing of this response, not the hint
    assert s21_db(res.ladder, rep.edges[0])[0] == pytest.approx(rep.peak_db - rep.aa_db, abs=1e-5)

    # an explicit edge attenuation changes the edge: at -3.0103 dB it is the forward 3 dB point
    high = verify(res.ladder, spec, aa_db=BUTTER_3DB, target_edges=(res.info["f3db"],),
                  target_f3db=(res.info["f3db"],))
    assert high.aa_db == pytest.approx(BUTTER_3DB)
    assert high.edges[0] == pytest.approx(res.info["f3db"], rel=1e-5)
    assert high.f3db[0] == pytest.approx(res.info["f3db"], rel=1e-5)
    assert high.passband_variation_db == pytest.approx(BUTTER_3DB, abs=2e-3)
    assert s21_db(res.ladder, high.edges[0])[0] == pytest.approx(high.peak_db - BUTTER_3DB, abs=1e-5)


@pytest.mark.parametrize("ftype,shape,expected_aa", [
    ("Lowpass", "Butterworth", BUTTER_3DB),
    ("Highpass", "Butterworth", BUTTER_3DB),
    ("Lowpass", "Chebyshev", RIPPLE),
    ("Highpass", "Chebyshev", RIPPLE),
])
def test_allpole_edges_and_three_db_points(ftype, shape, expected_aa):
    spec = FilterSpec(ftype=ftype, shape=shape, order=5, fc=100e6, ripple_db=RIPPLE)
    res = design(spec)
    rep = measured(res)
    assert rep.aa_db == pytest.approx(expected_aa)
    assert rep.edges == pytest.approx((spec.fc,), rel=1e-5)
    assert rep.f3db[0] == pytest.approx(target_f3db(res)[0], rel=1e-5)
    assert rep.passband_max_db == pytest.approx(rep.peak_db, abs=1e-9)
    assert rep.passband_min_db == pytest.approx(rep.peak_db - expected_aa, abs=2e-3)
    assert rep.passband_variation_db == pytest.approx(expected_aa, abs=2e-3)
    expected_rl = cheb_worst_return_loss(RIPPLE) if shape == "Chebyshev" else BUTTER_3DB
    assert rep.return_loss_db == pytest.approx(expected_rl, abs=0.05)
    assert s21_db(res.ladder, rep.edges[0])[0] == pytest.approx(rep.peak_db - expected_aa, abs=1e-5)


# ----------------------------------------------------------------- bandpass

@pytest.mark.parametrize("shape,aa,kwargs", [
    ("Chebyshev", RIPPLE, dict(bw=10e6, ripple_db=RIPPLE)),
    ("Butterworth", BUTTER_3DB, dict(bw=10e6)),
    ("Elliptic", RIPPLE, dict(bw=20e6, ripple_db=RIPPLE, amin_db=50)),
])
def test_bandpass_edges_center_bandwidth(shape, aa, kwargs):
    spec = FilterSpec(ftype="Bandpass", shape=shape, order=5, fc=100e6, **kwargs)
    res = design(spec)
    rep = measured(res)
    assert rep.edges == pytest.approx(res.info["edges"], rel=2e-5)
    assert rep.f3db == pytest.approx(res.info["f3db"], rel=2e-5)
    assert rep.center == pytest.approx(spec.fc, rel=1e-5)
    assert rep.bandwidth == pytest.approx(spec.bw, rel=1e-5)
    assert rep.peak_db == pytest.approx(0.0, abs=1e-4)
    assert rep.passband_max_db == pytest.approx(rep.peak_db, abs=1e-9)
    assert rep.passband_variation_db == pytest.approx(aa, abs=2e-3)
    assert rep.return_loss_db == pytest.approx(
        BUTTER_3DB if shape == "Butterworth" else cheb_worst_return_loss(RIPPLE), abs=0.05)
    for edge in rep.edges:
        assert s21_db(res.ladder, edge)[0] == pytest.approx(rep.peak_db - aa, abs=1e-5)
    if shape == "Butterworth":
        assert rep.f3db == pytest.approx(rep.edges, rel=1e-12)
    if shape == "Elliptic":
        assert rep.stop_freqs == pytest.approx(res.info["fs"])
        assert rep.stop_atten_db == pytest.approx((50.0, 50.0), abs=1e-3)
    else:
        assert rep.stop_freqs is None and rep.stop_atten_db is None


@pytest.mark.parametrize("subtype,fc,bw", [
    ("Shunt resonators, capacitive coupling", 100e6, 5e6),
    ("Coaxial resonators, capacitive coupling", 900e6, 40e6),
])
def test_coupled_resonator_and_tem_bandpass(subtype, fc, bw):
    spec = FilterSpec(ftype="Bandpass", shape="Chebyshev", subtype=subtype, order=5,
                      fc=fc, bw=bw, ripple_db=RIPPLE)
    res = design(spec)
    rep = measured(res)
    assert rep.edges == pytest.approx(res.info["edges"], rel=1e-4)
    assert rep.f3db == pytest.approx(res.info["f3db"], rel=2e-3)
    assert rep.center == pytest.approx(fc, rel=2e-4)
    assert rep.bandwidth == pytest.approx(bw, rel=2e-4)
    assert rep.passband_variation_db == pytest.approx(RIPPLE, abs=5e-3)
    assert rep.return_loss_db > 10.0
    for edge in rep.edges:
        assert s21_db(res.ladder, edge)[0] == pytest.approx(rep.peak_db - rep.aa_db, abs=1e-4)


@pytest.mark.parametrize("shape,aa,kwargs", [
    ("Chebyshev", RIPPLE, dict(bw=10e6, ripple_db=RIPPLE)),
    ("Butterworth", BUTTER_3DB, dict(bw=10e6)),
    ("Elliptic", RIPPLE, dict(bw=20e6, ripple_db=RIPPLE, amin_db=50)),
])
def test_bandstop_edges_bound_the_stopband(shape, aa, kwargs):
    spec = FilterSpec(ftype="Bandstop", shape=shape, order=5, fc=100e6, **kwargs)
    res = design(spec)
    rep = measured(res)
    assert rep.edges == pytest.approx(res.info["edges"], rel=2e-5)
    lo, hi = rep.edges
    assert lo < spec.fc < hi
    assert rep.f3db == pytest.approx(res.info["f3db"], rel=2e-5)
    assert rep.center == pytest.approx(spec.fc, rel=1e-5)
    assert rep.bandwidth == pytest.approx(spec.bw, rel=1e-5)
    assert rep.peak_db == pytest.approx(0.0, abs=1e-4)
    assert rep.passband_variation_db == pytest.approx(aa, abs=2e-3)
    assert rep.return_loss_db == pytest.approx(
        BUTTER_3DB if shape == "Butterworth" else cheb_worst_return_loss(RIPPLE), abs=0.05)
    # the edges are real -aa dB crossings
    for edge in rep.edges:
        assert s21_db(res.ladder, edge)[0] == pytest.approx(rep.peak_db - aa, abs=1e-5)
    # ... and they bound the attenuation region: passband outside, stopband inside
    outside = s21_db(res.ladder, [lo * 0.99, hi * 1.01])
    assert np.all(outside > rep.peak_db - aa)
    assert s21_db(res.ladder, [math.sqrt(lo * hi)])[0] < rep.peak_db - aa
    if shape == "Butterworth":
        assert rep.f3db == pytest.approx(rep.edges, rel=1e-12)
    if shape == "Elliptic":
        assert rep.stop_freqs == pytest.approx(res.info["fs"])
        assert rep.stop_atten_db == pytest.approx((50.0, 50.0), abs=1e-3)
    else:
        assert rep.stop_freqs is None and rep.stop_atten_db is None


# ----------------------------------------------------------------- hints, defaults, loss

@pytest.mark.parametrize("ftype,kwargs", [
    ("Lowpass", {}),
    ("Highpass", {}),
    ("Bandpass", dict(bw=10e6)),
    ("Bandstop", dict(bw=10e6)),
])
def test_default_hints_are_derived_from_the_spec(ftype, kwargs):
    spec = FilterSpec(ftype=ftype, shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE, **kwargs)
    res = design(spec)
    rep = verify(res.ladder, spec)                       # no target hints at all
    assert rep.aa_db == pytest.approx(RIPPLE)
    if ftype in ("Lowpass", "Highpass"):
        assert rep.edges == pytest.approx((spec.fc,), rel=1e-5)
    else:
        assert rep.edges == pytest.approx(res.info["edges"], rel=2e-5)
    assert rep.f3db == pytest.approx(target_f3db(res), rel=2e-5)
    assert rep.stop_freqs is None and rep.stop_atten_db is None


@pytest.mark.parametrize("ftype,kwargs", [
    ("Bandpass", dict(bw=10e6)),
    ("Bandstop", dict(bw=10e6)),
])
def test_targets_are_hints_not_measurements(ftype, kwargs):
    spec = FilterSpec(ftype=ftype, shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE, **kwargs)
    res = design(spec)
    info = res.info
    good = verify(res.ladder, spec, aa_db=info["aa_db"], target_edges=info["edges"],
                  target_f3db=info["f3db"])
    hints = tuple(x * 1.15 for x in info["edges"])
    wrong = verify(res.ladder, spec, aa_db=info["aa_db"], target_edges=hints,
                   target_f3db=(hints[0] * 0.95, hints[1] * 1.05))
    assert wrong.edges == pytest.approx(good.edges, rel=1e-5)
    assert wrong.f3db == pytest.approx(good.f3db, rel=1e-5)
    assert good.edges == pytest.approx(info["edges"], rel=2e-5)
    assert wrong.edges != pytest.approx(hints, rel=1e-2)


@pytest.mark.parametrize("ftype", ["Lowpass", "Highpass", "Bandpass", "Bandstop"])
def test_lossy_q_edges_are_actual_crossings(ftype):
    kwargs = dict(bw=10e6) if ftype in ("Bandpass", "Bandstop") else {}
    spec = FilterSpec(ftype=ftype, shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE,
                      q_l=2000, q_c=4000, **kwargs)
    res = design(spec)
    rep = measured(res)
    assert rep.edges is not None and rep.f3db is not None
    assert rep.peak_db < 0.05
    for edge in rep.edges:
        assert s21_db(res.ladder, edge)[0] == pytest.approx(rep.peak_db - rep.aa_db, abs=1e-5)
    assert rep.passband_variation_db >= RIPPLE - 1e-6
    assert rep.return_loss_db is not None and rep.return_loss_db > 5.0
    if kwargs:
        lo, hi = rep.edges
        assert lo < spec.fc < hi
        # loss moves the actual 0.1 dB edges, but they stay in the right neighbourhood
        assert lo == pytest.approx(res.info["edges"][0], rel=0.1)
        assert hi == pytest.approx(res.info["edges"][1], rel=0.1)
        if ftype == "Bandstop":
            assert s21_db(res.ladder, math.sqrt(lo * hi))[0] < rep.peak_db - rep.aa_db - 5.0
    else:
        assert rep.edges[0] == pytest.approx(spec.fc, rel=0.02)


# ----------------------------------------------------------------- manual edits, terminations

def test_manual_branch_edit_changes_measurement_without_mutating_the_circuit():
    spec = FilterSpec(shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE)
    res = design(spec)
    lad = res.ladder
    first = measured(res)
    index = next(i for i, b in enumerate(lad.branches) if b.kind == "L")
    branch = lad.branches[index]
    original = float(branch.L)
    branch.L = original * 1.2
    # The GUI's manual-edit state lives outside this module; a marker on the branch
    # object stands in for it and must survive verify() untouched.
    branch.manually_modified = True
    branches_before = [dict(vars(b)) for b in lad.branches]
    notes_before = dict(lad.notes)
    q_before = (lad.q_l, lad.q_c)
    spec_before = replace(spec)

    second = measured(res)                       # stale forward hints are only hints
    assert second.edges is not None
    assert second.edges[0] < first.edges[0] * 0.95
    assert second.edges[0] != pytest.approx(first.edges[0], rel=1e-3)
    assert s21_db(lad, second.edges[0])[0] == pytest.approx(second.peak_db - second.aa_db, abs=1e-5)

    assert lad.branches[index] is branch
    assert branch.L == pytest.approx(original * 1.2)
    assert getattr(branch, "manually_modified", False) is True
    assert [dict(vars(b)) for b in lad.branches] == branches_before
    assert lad.notes == notes_before
    assert (lad.q_l, lad.q_c) == q_before
    assert spec == spec_before


@pytest.mark.parametrize("ftype,shape,order,expected_peak", [
    ("Lowpass", "Chebyshev, singly terminated", 4, RIPPLE),
    ("Highpass", "Butterworth, singly terminated", 5, 0.0),
])
def test_singly_terminated_has_no_return_loss(ftype, shape, order, expected_peak):
    spec = FilterSpec(ftype=ftype, shape=shape, order=order, fc=100e6, ripple_db=RIPPLE)
    res = design(spec)
    rep = measured(res)
    assert rep.single_terminated == res.ladder.single_terminated
    assert rep.single_terminated in ("open", "short")
    assert rep.return_loss_db is None
    assert rep.edges[0] == pytest.approx(spec.fc, rel=1e-5)
    assert rep.f3db[0] == pytest.approx(target_f3db(res)[0], rel=1e-5)
    assert rep.peak_db == pytest.approx(expected_peak, abs=2e-4)
    assert rep.passband_variation_db == pytest.approx(rep.aa_db, abs=2e-3)


def test_arithmetic_center_and_bandwidth_for_symmetric_bandpass():
    spec = FilterSpec(ftype="Bandpass", shape="Chebyshev", subtype=SYMMETRIC, order=3,
                      fc=100e6, bw=30e6, ripple_db=0.5)
    res = design(spec)
    info = res.info
    rep = measured(res)
    assert rep.edges == pytest.approx(info["edges"], rel=2e-3)
    lo, hi = rep.edges
    assert rep.center == pytest.approx((lo + hi) / 2.0, rel=1e-12)
    assert rep.bandwidth == pytest.approx(hi - lo, rel=1e-12)
    assert rep.bandwidth == pytest.approx(spec.bw, rel=2e-3)
    assert rep.center == pytest.approx(spec.fc, rel=2e-3)
    assert rep.f3db == pytest.approx(info["f3db"], rel=5e-3)
    assert rep.return_loss_db > 8.0
    geom = verify(res.ladder, spec, aa_db=info["aa_db"], target_edges=info["edges"],
                  target_f3db=info["f3db"], arithmetic=False)
    assert geom.center == pytest.approx(math.sqrt(lo * hi), rel=1e-12)
    assert rep.center > geom.center
    assert abs(rep.center - geom.center) > 1e-3 * spec.fc
    # with arithmetic=True and no target_edges, the hints are fc -+ bw/2
    derived = verify(res.ladder, spec, aa_db=info["aa_db"], target_f3db=info["f3db"],
                     arithmetic=True)
    assert derived.edges == pytest.approx(rep.edges, rel=1e-6)


# ----------------------------------------------------------------- stopband, missing edges

def test_stopband_fields_follow_target_fs():
    spec = FilterSpec(ftype="Lowpass", shape="Elliptic", order=5, fc=100e6,
                      ripple_db=RIPPLE, amin_db=50)
    res = design(spec)
    info = res.info
    fs = float(info["fs"])

    def run(target_fs=None):
        return verify(res.ladder, spec, aa_db=info["aa_db"], target_edges=(spec.fc,),
                      target_f3db=(info["f3db"],), target_fs=target_fs)

    none = run()
    assert none.stop_freqs is None and none.stop_atten_db is None
    one = run(fs)
    assert one.stop_freqs == (fs,)
    assert one.stop_atten_db == pytest.approx((50.0,), abs=1e-3)
    far = fs * 1.2
    multi = run((far, fs))
    assert multi.stop_freqs == (far, fs)                  # order is preserved
    expected = tuple(multi.peak_db - v for v in s21_db(res.ladder, (far, fs)))
    assert multi.stop_atten_db == pytest.approx(expected, abs=1e-9)
    assert multi.stop_atten_db[1] == pytest.approx(50.0, abs=1e-3)


@pytest.mark.parametrize("ftype,kwargs", [
    ("Lowpass", {}),
    ("Bandpass", dict(bw=20e6)),
    ("Bandstop", dict(bw=20e6)),
])
def test_unreachable_edge_level_clears_only_dependent_fields(ftype, kwargs):
    spec = FilterSpec(ftype=ftype, shape="Elliptic", order=5, fc=100e6, ripple_db=RIPPLE,
                      amin_db=50, **kwargs)
    res = design(spec)
    info = res.info
    rep = verify(res.ladder, spec, aa_db=1000.0, target_edges=target_edges(res),
                 target_f3db=target_f3db(res), target_fs=info["fs"])
    assert rep.aa_db == 1000.0
    assert rep.edges is None
    assert rep.f3db == pytest.approx(target_f3db(res), rel=1e-5)
    assert rep.center is None and rep.bandwidth is None
    assert rep.passband_min_db is None and rep.passband_max_db is None
    assert rep.passband_variation_db is None
    assert rep.return_loss_db is None
    fs = info["fs"]
    fs_expected = tuple(fs) if isinstance(fs, (tuple, list)) else (float(fs),)
    assert rep.stop_freqs == pytest.approx(fs_expected)
    expected = tuple(rep.peak_db - v for v in s21_db(res.ladder, fs_expected))
    assert rep.stop_atten_db == pytest.approx(expected, abs=1e-6)
    assert rep.peak_db == pytest.approx(0.0, abs=1e-4)


# ----------------------------------------------------------------- E-series, mpmath

def test_standard_value_ladder_is_measured_as_built():
    spec = FilterSpec(shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE,
                      std_series="5% (E24)")
    res = design(spec)
    rep = measured(res)
    assert rep.edges is not None and rep.f3db is not None
    # E24 elements move the actual edge and 3 dB point away from the ideal targets.
    assert rep.edges[0] != pytest.approx(spec.fc, rel=1e-5)
    assert rep.f3db[0] != pytest.approx(res.info["f3db"], rel=1e-5)
    assert s21_db(res.ladder, rep.edges[0])[0] == pytest.approx(rep.peak_db - rep.aa_db, abs=1e-5)
    assert res.info["std"]["series_l"] == "E24"


def test_mpmath_branch_values_are_cast_without_mutation():
    spec = FilterSpec(shape="Chebyshev", order=5, fc=100e6, ripple_db=RIPPLE)
    res = design(spec)
    lad = res.ladder
    for branch in lad.branches:
        if branch.L is not None:
            branch.L = mp.mpf(branch.L)
        if branch.C is not None:
            branch.C = mp.mpf(branch.C)
    before = [(b.L, b.C) for b in lad.branches]
    rep = measured(res)
    baseline = measured(design(spec))
    assert rep.edges == pytest.approx(baseline.edges, rel=1e-12)
    assert [(b.L, b.C) for b in lad.branches] == before
    assert all(isinstance(b.L, mp.mpf) for b in lad.branches if b.L is not None)
    assert all(isinstance(b.C, mp.mpf) for b in lad.branches if b.C is not None)
