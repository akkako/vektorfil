"""Tests for identifying the approximation family from a lossless ladder response."""
from dataclasses import replace

import pytest

from vektorfil.analysis import identify, reverse
from vektorfil.filters import FilterSpec, design


def _lossless_response(res):
    lad = replace(res.ladder, q_l=None, q_c=None)
    spec = res.spec
    info = res.info
    if spec.ftype in ("Bandpass", "Bandstop") and info.get("edges") is not None:
        edges = tuple(float(x) for x in info["edges"])
    else:
        edges = (float(spec.fc),)
    f3 = info.get("f3db")
    if f3 is None:
        target_f3db = None
    elif isinstance(f3, (tuple, list)):
        target_f3db = tuple(float(x) for x in f3)
    else:
        target_f3db = (float(f3),)
    fs = info.get("fs")
    if fs is None:
        target_fs = None
    elif isinstance(fs, (tuple, list)):
        target_fs = tuple(float(x) for x in fs)
    else:
        target_fs = (float(fs),)
    report = reverse.verify(lad, spec, aa_db=info.get("aa_db"), target_edges=edges,
                            target_f3db=target_f3db, target_fs=target_fs,
                            arithmetic=bool(info.get("arithmetic", False)))
    return lad, report


@pytest.mark.parametrize("shape", ["Butterworth", "Chebyshev", "Bessel"])
def test_ideal_approximation_is_identified(shape):
    spec = FilterSpec(ftype="Lowpass", shape=shape, order=5, fc=100e6)
    result = design(spec)
    lad, report = _lossless_response(result)
    match = identify.match_approximation(
        lad, spec, report, candidates=("Butterworth", "Chebyshev", "Bessel"), current=shape)
    assert match.best == shape
    assert match.chosen == shape
    assert not match.changed
    assert not match.uncertain


def test_mislabeled_current_family_switches_to_the_response():
    spec = FilterSpec(ftype="Lowpass", shape="Bessel", order=5, fc=100e6)
    result = design(spec)
    lad, report = _lossless_response(result)
    wrong = replace(spec, shape="Butterworth")
    match = identify.match_approximation(
        lad, wrong, report, candidates=("Butterworth", "Chebyshev", "Bessel"),
        current="Butterworth")
    assert match.best == "Bessel"
    assert match.chosen == "Bessel"
    assert match.changed
    assert not match.uncertain


def test_chebyshev_mislabeled_as_bessel_switches():
    spec = FilterSpec(ftype="Lowpass", shape="Chebyshev", order=5, fc=100e6, ripple_db=0.1)
    result = design(spec)
    lad, report = _lossless_response(result)
    wrong = replace(spec, shape="Bessel")
    match = identify.match_approximation(
        lad, wrong, report, candidates=("Butterworth", "Chebyshev", "Bessel"),
        current="Bessel")
    assert match.best == "Chebyshev"
    assert match.chosen == "Chebyshev"
    assert match.changed


def test_standard_values_and_coupled_topology_keep_the_current_family():
    spec = FilterSpec(ftype="Bandpass", shape="Chebyshev",
                      subtype="Shunt resonators, capacitive coupling",
                      order=5, fc=100e6, bw=10e6, ripple_db=0.1,
                      std_series_l="E24", std_series_c="E24")
    result = design(spec)
    lad, report = _lossless_response(result)
    match = identify.match_approximation(
        lad, spec, report, candidates=("Butterworth", "Chebyshev", "Bessel"),
        current="Chebyshev")
    assert match.best == "Chebyshev"
    assert match.chosen == "Chebyshev"
    assert not match.uncertain


def test_choose_approximation_requires_a_decisive_improvement():
    errors = {"Butterworth": 1.0, "Chebyshev": 0.8, "Bessel": 2.0}
    best, chosen, uncertain = identify.choose_approximation(errors, "Butterworth", min_gain=0.65)
    assert (best, chosen, uncertain) == ("Chebyshev", "Butterworth", True)

    errors = {"Butterworth": 1.0, "Chebyshev": 0.6, "Bessel": 2.0}
    best, chosen, uncertain = identify.choose_approximation(errors, "Butterworth", min_gain=0.65)
    assert (best, chosen, uncertain) == ("Chebyshev", "Chebyshev", False)

    errors = {"Butterworth": 0.5, "Chebyshev": 0.8, "Bessel": 2.0}
    best, chosen, uncertain = identify.choose_approximation(errors, "Butterworth", min_gain=0.65)
    assert (best, chosen, uncertain) == ("Butterworth", "Butterworth", False)

    errors = {"Butterworth": 1.0, "Chebyshev": 0.8, "Bessel": float("nan")}
    best, chosen, uncertain = identify.choose_approximation(errors, "Bessel", min_gain=0.65)
    assert uncertain
    assert chosen == "Bessel"
    assert best == "Chebyshev"


@pytest.mark.parametrize(("shape", "ftype"), [("Chebyshev", "Lowpass"),
                                               ("Elliptic", "Lowpass"),
                                               ("Chebyshev", "Highpass"),
                                               ("Chebyshev", "Bandpass"),
                                               ("Elliptic", "Bandpass"),
                                               ("Chebyshev", "Bandstop"),
                                               ("Elliptic", "Bandstop")])
def test_measure_passband_ripple_recovers_the_design_ripple(shape, ftype):
    spec = FilterSpec(ftype=ftype, shape=shape, order=5, fc=100e6, bw=20e6,
                      ripple_db=0.1, amin_db=60)
    result = design(spec)
    lad, report = _lossless_response(result)
    assert identify.measure_passband_ripple(lad, report, ftype) == pytest.approx(0.1, abs=0.002)


def test_measure_passband_ripple_is_none_for_butterworth():
    spec = FilterSpec(ftype="Lowpass", shape="Butterworth", order=5, fc=100e6)
    result = design(spec)
    lad, report = _lossless_response(result)
    assert identify.measure_passband_ripple(lad, report, spec.ftype) is None


def test_measure_passband_ripple_follows_a_component_change():
    spec = FilterSpec(ftype="Lowpass", shape="Chebyshev", order=5, fc=100e6, ripple_db=0.1)
    result = design(spec)
    branch = next(b for b in result.ladder.branches if getattr(b, "L", None))
    branch.L = float(branch.L) * 1.15
    lad, report = _lossless_response(result)
    ripple = identify.measure_passband_ripple(lad, report, spec.ftype)
    assert ripple is not None
    assert ripple > 0.1


def test_missing_frequency_data_is_uncertain():
    class Report:
        f3db = None
        peak_db = 0.0

    spec = FilterSpec(ftype="Lowpass", shape="Butterworth", order=3, fc=100e6)
    match = identify.match_approximation(object(), spec, Report(), current="Butterworth")
    assert match.uncertain
    assert match.chosen == "Butterworth"
