"""The interactive design layer: a FilterSpec in, a finished DesignResult out.

    design     FilterSpec -> design() -> DesignResult; circuit names; order estimate
    stdvalues  E-series standard values with snap-and-retune
    diplexer   lowpass/highpass diplexers from singly terminated channels
    project    design files (.vfil)
"""
from .design import (COUPLED, SERIES_FIRST, SHAPES, SHUNT_FIRST, SYMMETRIC, TYPES, ZIGZAG, DesignResult,
                     FilterSpec, approximation_label, canonical_subtype, design, estimate_orders,
                     resonator_unit, response_label, series_label, shape_label, subtypes, subtype_label,
                     auto_freqs, legacy_std_series, std_label, std_selection)
from .stdvalues import SERIES_NAMES, TOLERANCES

__all__ = ["COUPLED", "SERIES_FIRST", "SHAPES", "SHUNT_FIRST", "SYMMETRIC", "TYPES", "ZIGZAG", "DesignResult",
           "FilterSpec", "approximation_label", "canonical_subtype", "design", "estimate_orders",
           "resonator_unit", "response_label", "series_label", "shape_label", "subtypes", "subtype_label",
           "auto_freqs", "SERIES_NAMES", "TOLERANCES", "legacy_std_series", "std_label", "std_selection"]
