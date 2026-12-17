"""Design files (.vfil): a FilterSpec, plus window settings, as readable JSON.

    {"format": "vektorfil-design", "version": 1, "program": "1.1.0",
     "spec": {"ftype": "Lowpass", "shape": "Chebyshev", ...},
     "view": {...}}                       # free-form window state (plot range, markers ...)

Infinite mask frequencies are stored as null.  Unknown keys are ignored when reading
and missing ones take their defaults, so files stay readable across versions; old
circuit names are translated by design() as usual.

The free-form view may also carry the circuit that was on screen when the file was
saved (see result_to_dict / result_from_dict).  That keeps manual component edits and
an unrounded ideal reference alive across sessions; older files without it still open
and can be redesigned with the Forward Design button.
"""
from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from vektorfil import __version__
from vektorfil.filters.design import DesignResult, FilterSpec
from vektorfil.synth.ladder import Branch
from vektorfil.synth.network import Ladder

FORMAT = "vektorfil-design"
SUFFIX = ".vfil"


def json_safe(value):
    """Convert tuples, numpy/mpmath scalars and non-finite floats to JSON-safe data.

    Non-finite floats become tagged maps instead of JavaScript's non-standard
    Infinity/NaN, so a file stays valid JSON for other readers too.
    """
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, int):
        return value
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return str(value)
    if math.isnan(f):
        return {"__float__": "nan"}
    if math.isinf(f):
        return {"__float__": "inf" if f > 0 else "-inf"}
    return f


def json_restore(value):
    """Inverse of :func:`json_safe` (list/tuple identity is deliberately not kept)."""
    if isinstance(value, dict):
        if set(value) == {"__float__"}:
            return float(value["__float__"])
        return {k: json_restore(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_restore(v) for v in value]
    return value


def _number(value):
    """Restore a scalar branch value, or None."""
    value = json_restore(value)
    return None if value is None else float(value)


def ladder_to_dict(lad: Ladder) -> dict:
    """Ladder -> JSON-safe dict, keeping branch types and TEM line data."""
    return {
        "branches": [{"pos": b.pos, "kind": b.kind,
                      "L": json_safe(b.L), "C": json_safe(b.C),
                      "z0": json_safe(b.z0), "theta": json_safe(b.theta),
                      "f_ref": json_safe(b.f_ref)} for b in lad.branches],
        "r_source": json_safe(lad.r_source),
        "r_load": json_safe(lad.r_load),
        "title": lad.title,
        "notes": json_safe(lad.notes),
        "q_l": json_safe(lad.q_l),
        "q_c": json_safe(lad.q_c),
    }


def ladder_from_dict(d: dict) -> Ladder:
    """JSON-safe dict -> Ladder.  Unknown extra keys are ignored."""
    branches = [Branch(pos=str(b.get("pos")), kind=str(b.get("kind")),
                       L=_number(b.get("L")), C=_number(b.get("C")),
                       z0=_number(b.get("z0")), theta=_number(b.get("theta")),
                       f_ref=_number(b.get("f_ref"))) for b in d.get("branches", [])]
    return Ladder(branches,
                  r_source=float(json_restore(d.get("r_source", 50.0))),
                  r_load=float(json_restore(d.get("r_load", 50.0))),
                  title=str(d.get("title", "")),
                  notes=json_restore(d.get("notes", {})) or {},
                  q_l=_number(d.get("q_l")), q_c=_number(d.get("q_c")))


def result_to_dict(res: DesignResult) -> dict:
    """A finished design -> JSON-safe data for a design file's view state."""
    return {"spec": spec_to_dict(res.spec),
            "ladder": ladder_to_dict(res.ladder),
            "ideal_ladder": ladder_to_dict(res.ideal_ladder) if res.ideal_ladder is not None else None,
            "g_values": json_safe(res.g_values),
            "g_labels": json_safe(res.g_labels),
            "info": json_safe(res.info),
            "warnings": json_safe(res.warnings),
            "seconds": json_safe(res.seconds)}


def result_from_dict(d: dict) -> DesignResult:
    """JSON-safe data from a design file's view state -> DesignResult."""
    return DesignResult(spec=spec_from_dict(d.get("spec", {})),
                        ladder=ladder_from_dict(d.get("ladder", {})),
                        g_values=json_restore(d.get("g_values", [])),
                        g_labels=json_restore(d.get("g_labels", [])),
                        info=json_restore(d.get("info", {})),
                        warnings=json_restore(d.get("warnings", [])),
                        seconds=float(d.get("seconds", 0.0) or 0.0),
                        ideal_ladder=(ladder_from_dict(d["ideal_ladder"])
                                      if d.get("ideal_ladder") else None))


def spec_to_dict(spec: FilterSpec) -> dict:
    """FilterSpec -> plain JSON-safe dict."""
    d = dataclasses.asdict(spec)
    d["mask"] = [[a, None if math.isinf(b) else b, db] for a, b, db in spec.mask]
    return d


def spec_from_dict(d: dict) -> FilterSpec:
    """Plain dict -> FilterSpec (unknown keys ignored, missing keys default)."""
    names = {f.name for f in dataclasses.fields(FilterSpec)}
    kw = {k: v for k, v in d.items() if k in names}
    if "mask" in kw:
        kw["mask"] = tuple((float(a), math.inf if b is None else float(b), float(db)) for a, b, db in kw["mask"])
    return FilterSpec(**kw)


def save(path, spec: FilterSpec, view: dict | None = None) -> None:
    """Write a design file."""
    doc = {"format": FORMAT, "version": 1, "program": __version__,
           "spec": spec_to_dict(spec), "view": view or {}}
    Path(path).write_text(json.dumps(doc, indent=2), encoding="utf-8")


def load(path) -> tuple[FilterSpec, dict]:
    """Read a design file: (spec, view)."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("format") != FORMAT:
        raise ValueError(QCoreApplication.translate("Project", "not a VektorFIL design file"))
    return spec_from_dict(doc.get("spec", {})), doc.get("view", {})
