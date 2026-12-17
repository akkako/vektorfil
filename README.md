# VektorFIL

by Pieter Ibelings

An educational RF filter design tool.  The goal: a simple, interactive workflow -- pick
a filter, type values, press **Forward Design** to synthesize the circuit, edit components
directly on the schematic, and press **Reverse Verification** to measure the response --
on top of a real network-synthesis engine rather than tables.

VektorFIL was created from scratch by Pieter Ibelings with the help of Claude (Anthropic's
AI assistant).  Everything is written from published theory (see *References*); no code or
data from other programs is used.  Worked examples from the public-domain S/FILSYN manuals
serve only as reference results to test against.

## Download

Get the program from the [latest release](https://github.com/ibelinp/vektorfil/releases/latest).
No Python needed. `1.1.0` below stands for the version you download.

### Windows

Run **VektorFIL-1.1.0-setup.exe** (installs for the current user, no administrator rights
needed), or unzip **VektorFIL-1.1.0-windows.zip** anywhere and run `VektorFIL.exe`.
If Windows SmartScreen warns, click **More info -> Run anyway**.

### macOS (Apple silicon: M1 or newer)

1. Download **VektorFIL-1.1.0-macos-arm64.zip** and double-click it to unzip.
2. Drag **VektorFIL.app** into your **Applications** folder.
3. Open it. The first time, macOS blocks it because the app is not notarized by Apple
   (that requires a paid developer account). Click **Done**, then open
   **System Settings -> Privacy & Security**, scroll down and click **Open Anyway** next to
   the VektorFIL message, and confirm. From then on it opens normally.

If macOS says the app "is damaged", open Terminal and run
`xattr -dr com.apple.quarantine /Applications/VektorFIL.app`, then open it again.
Intel Macs: run from source (below).

### Linux (x86-64: Ubuntu 22.04, Debian 12, Fedora 36 or newer)

```bash
tar xzf VektorFIL-1.1.0-linux-x86_64.tar.gz
VektorFIL/VektorFIL
```

If Qt reports a missing "xcb" plugin, install `libxcb-cursor0` (Ubuntu/Debian) or
`xcb-util-cursor` (Fedora).

The Windows and Linux release builds and release publishing are made by GitHub Actions
(`.github/workflows/build.yml`); the Apple-silicon macOS package is tested, built and
attached to the same release by `.github/workflows/macos.yml`. The Windows/Linux tests run
on every push; macOS tests and builds run for release tags and can be dispatched manually.

## Running from source

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m vektorfil                        # or double-click "VektorFIL Filter.bat"
.venv/Scripts/python -m pytest tests                    # regression tests
.venv/Scripts/python -m vektorfil --selftest            # quick check without a window
```

## Languages

The interface is internationalised with Qt translation catalogues. It starts in the
language of the operating system, so a Simplified Chinese system gets the Chinese
interface automatically. The language can be changed at any time from the **Language**
menu in the main and diplexer windows (English, 简体中文, or Follow system); the choice is
saved for the next start. The complete user guide is translated as well
([English](docs/index.html) / [简体中文](docs/index.zh-CN.html)) and **Help -> User guide**
opens the edition matching the interface language. The guides are also published online at
[akkako.github.io/vektorfil](https://akkako.github.io/vektorfil/) ([简体中文](https://akkako.github.io/vektorfil/index.zh-CN.html)).

For scripts and shortcuts the language can also be forced for one run:

```bash
python -m vektorfil --lang zh_CN
python -m vektorfil --lang en
VEKTORFIL_LANGUAGE=zh_CN python -m vektorfil     # PowerShell: $env:VEKTORFIL_LANGUAGE = "zh_CN"
```

The command line option wins over the environment variable, which wins over the saved
menu choice; without any of them the system locale is used. Unsupported languages fall
back to English.

The translation sources and compiled catalogues live in `vektorfil/translations/`
(`vektorfil_zh_CN.ts` / `.qm`). The plot right-click menus come from pyqtgraph and have
their own Chinese catalogue there (`pyqtgraph_zh_CN.ts` / `.qm`); both are loaded together.
After changing interface text, refresh the catalogues with
`python tools/update_translations.py` and translate the new entries; the `.qm` files are
compiled as part of the same command. Qt Linguist or any text editor can be used. See
[docs/i18n.md](docs/i18n.md) for the architecture and for adding another language.

## Making a release

Releases are built and published by GitHub Actions when a version tag is pushed. Two
workflows run from the tag:

- `.github/workflows/build.yml` tests Windows and Linux, builds their packages and creates
  (or updates) the GitHub release.
- `.github/workflows/macos.yml` tests and builds the Apple-silicon macOS package and
  attaches it to that release. If a GitHub-hosted macOS runner is unavailable, use
  **Actions → macOS → Run workflow** with the release tag to retry later.

A branch push runs the Windows/Linux tests and builds and keeps their outputs as workflow
artifacts.

1. **Version**: set `__version__` in `vektorfil/__init__.py` (for example `1.2.0`), run the
   tests, commit on `main` and push. The tag must be `v` followed by that version.
2. **Release notes** (optional): add `docs/release-notes/v1.2.0.md`. If there is no notes
   file for the tag, GitHub's generated release notes are used.
3. **Tag**: create and push an annotated tag:

   ```bash
   git tag -a v1.2.0 -m "VektorFIL 1.2.0"
   git push origin v1.2.0
   ```

4. **Packages**:
   - Windows: `VektorFIL-1.2.0-setup.exe` (Inno Setup, current-user install) and
     `VektorFIL-1.2.0-windows.zip` (portable), from `build.yml`;
   - Linux (x86-64): `VektorFIL-1.2.0-linux-x86_64.tar.gz`, from `build.yml`;
   - macOS (Apple silicon): `VektorFIL-1.2.0-macos-arm64.zip`, from `macos.yml` and
     attached to the same release.

   The Build release job checks that the tag matches `__version__` and creates (or updates)
   the release with its versioned notes. The macOS workflow checks the same tag/version,
   waits for the release if it finishes first, then uploads its package. The Windows runner
   installs Inno Setup automatically if it is not already there. To add a macOS package
   later, open **Actions → macOS → Run workflow**, enter the release tag, and run it. Branch
   pushes and manual Build runs keep their outputs as workflow artifacts without publishing
   a release.

The build scripts can still be run locally: `tools/build_windows.py` on Windows (PyInstaller
and Inno Setup 6; set `VEKTORFIL_BUILD` to change the output folder, which defaults to
`%USERPROFILE%/VektorFIL-build`) and `tools/build_unix.py` on macOS or Linux.
`tools/requirements-build.txt` pins the library versions for CI and local builds.
`tools/collect_licenses.py` refreshes `THIRD_PARTY_LICENSES.txt` and runs as part of the
Windows build; a native-code Windows build with Nuitka is available with `--nuitka`. The
macOS app is signed ad hoc only (no paid Apple developer account), hence the one-time
"Open Anyway" for users.

## What it does

| Response | Approximations | Circuits |
|---|---|---|
| Lowpass / Highpass | Butterworth, Chebyshev, Bessel, Elliptic (odd; even type B/C), singly terminated Butterworth/Chebyshev/Elliptic | Shunt element first, series element first |
| Bandpass, all-pole | Butterworth, Chebyshev, Bessel | Shunt/series element first (full transform); shunt resonators with capacitive or inductive coupling; series resonators with shunt-C coupling; tubular; tumbular; coaxial resonators with capacitive coupling; quasi-symmetric (Carassa) |
| Bandpass, elliptic | Elliptic | Shunt/series element first (full transform); zig-zag with fewest inductors (Saal–Ulbrich, even orders) |
| Bandstop | all | Shunt element first, series element first |

Singly terminated filters (source resistance on one side, the other end open or shorted)
are the building blocks of diplexers and multiplexers.

Options: edge attenuation, elliptic by Amin, Fs or a stepped stopband mask, end coils for a
wider tubular range, component Q, a live order estimate.  Extras: independent
inductor/capacitor E-series and tolerances (E12/E24/E48/E96 with forward-design
snap-and-retune), manual **Forward Design** and **Reverse Verification** buttons,
double-click component editing with the response measured from the schematic values,
exact band edges for coupled-resonator filters, plot markers, Smith chart, step and impulse
response, Monte Carlo tolerance analysis, an air-core coil calculator, design files that
keep manual component changes, PDF reports, SPICE and Touchstone (.s2p) export.

The bottom **Forward Design** button is the only step that synthesizes a new circuit and
applies E-series matching. Double-click an element in the schematic to change its value:
the existing curves and summary stay as they are until you press **Reverse Verification**,
which measures the current schematic values (using the component Q fields) without
synthesizing or snapping anything. Reverse Verification also re-identifies the
approximation from the response and backfills the measurable specification fields from
the current schematic: source resistance, cutoff or centre frequency, bandwidth, ripple,
edge attenuation and — for elliptic filters — Amin or Fs. Edge attenuation is reset to
its native default (3.0103 dB for Butterworth/Bessel, the band ripple for
Chebyshev/elliptic). Elliptic circuits keep their finite-zero topology; Mask mode is left
untouched. If the best approximation is not
decisively better than the current one, the current approximation is kept and the summary
says so. The inferred values become the new Forward Design baseline and are written to the
design file. Specification inference uses the lossless element values, because the target
prototype is independent of component Q; the plotted response, measured band edges and
summary still use the Q fields, and a note says so while Q is active. Structural settings
follow the current circuit; Q, E-series/tolerance and the order-estimate helper stay as
currently selected. Design files store the current circuit, so manual edits survive
closing and reopening the program; design files written by older versions have no stored
circuit and are synthesized with Forward Design after opening.

## Code map

```
vektorfil/
  synth/                 the synthesis engine (pure math, no GUI)
    poly.py              high-precision (mpmath, 50 digits) polynomial helpers
    approx.py            lowpass approximations: E(s), F(s), P(s) for Butterworth,
                         Chebyshev, Bessel, elliptic, and equiripple with arbitrary zeros
    placer.py            PLACER: minimax placement of transmission zeros against a
                         stopband mask; even-order elliptic types B and C
    ladder.py            Darlington ladder synthesis by zero shifting (lowpass)
    bandpass.py          direct bandpass synthesis: bandpass E/F/P (geometric or
                         equiripple with any DC/infinity zero split) and a search over
                         extraction sequences (finds e.g. the zig-zag filter)
    bandxform.py         exact element-wise lowpass -> bandpass / bandstop transforms
    coupled.py           narrow-band coupled-resonator bandpass (top C, top L, shunt C,
                         tubular, top C with TEM line resonators) from external Q and
                         coupling coefficients
    symmetric.py         symmetry-preserving bandpass (inverter design + refinement)
    network.py           Ladder: element list, scaling, ABCD analysis, S-parameters
  filters/               the interactive design layer
    design.py            FilterSpec -> design() -> DesignResult (ladder + info); circuit
                         names; stepped stopband masks; order estimate
    stdvalues.py         E-series grids and snap-and-retune, independently for L and C
    diplexer.py          lowpass/highpass diplexer from singly terminated channels
    project.py           design files (.vfil, JSON)
  analysis/              tools that work on a finished design (numpy/scipy, no synthesis)
    montecarlo.py        component-tolerance spread of the response
    timedomain.py        step and impulse response by inverse FFT
    coil.py              single-layer air-core coils (Wheeler 1982)
    reverse.py           measured band edges, 3 dB points, passband variation, return
                         loss and stopband attenuation of the schematic values
    identify.py          fits Butterworth/Chebyshev/Bessel to a lossless response and
                         measures passband ripple for Reverse Verification's backfill
  gui/
    filter_window.py     main window (PySide6 / Qt), manual Forward Design in a worker
                         thread, Reverse Verification, double-click editing, markers,
                         design files, menus, About box, --selftest
    diplexer_window.py   diplexer designer (Tools -> Diplexer...)
    schematic.py         schematic drawing with measured, non-overlapping labels
    smith.py             Smith chart of S11
    montecarlo_tab.py    the Monte Carlo tab
    coil_dialog.py       Tools -> Air-core coil
    report.py            File -> Export report (PDF)
    plotstyle.py         shared plot colours and styling
    widgets.py           small shared widgets (combo boxes with language-independent values)
  i18n.py                runtime language selection and Qt translator loading
  translations/          Qt translation catalogues (vektorfil_zh_CN.*, pyqtgraph_zh_CN.*)
  app_paths.py           where logs (AppData) and bundled resources live
tests/                   pytest regression tests (closed-form values, published
                         S/FILSYN examples, simulated responses)
examples/                small scripts (plots)
tools/                   release tooling: build_windows.py (Windows installer and zip),
                         build_unix.py (macOS app / Linux archive), requirements-build.txt
                         (pinned versions), collect_licenses.py, make_icon.py,
                         update_translations.py (refresh and compile the Qt catalogues)
.github/workflows/       build.yml: Windows/Linux tests, builds and tag publishing;
                         macos.yml: macOS tests/build and attachment to the release;
                         pages.yml: GitHub Pages deployment of docs/
installer/               Inno Setup script for the Windows installer
assets/                  program icon
_ref/                    reference material: S/FILSYN downloads, extracted manual text,
                         DESIGN_NOTES.md (summary of the S/FILSYN manuals), tools
```

### How a design is made

1. **Approximation** (`approx.py`, `placer.py`, `bandpass.equiripple`): build the
   polynomials of the transfer function, E(s) (Hurwitz), F(s) (reflection) and P(s)
   (transmission), with E·E* = F·F* + P·P* (Feldtkeller).  Equiripple passbands with
   arbitrary transmission zeros use Cameron's generalized-Chebyshev recursion (lowpass) or
   a weighted Remez exchange in ω² (bandpass).
2. **Synthesis** (`ladder.py`, `bandpass.py`): the input impedance Z = (E+F)/(E−F) is
   taken apart one transmission zero at a time — full removal of poles at DC or infinity,
   *zero shifting* by partial removal, then extraction of the resonator.  All of this runs
   at 50 significant digits; S/FILSYN used 128-bit arithmetic for the same reason.
3. **Realization** (`design.py`, `bandxform.py`, `coupled.py`): scale to the requested
   impedance and frequency, transform, or build coupled-resonator forms.
4. **Analysis** (`network.py`): ABCD-matrix chain → S11, S21, group delay, with optional
   component Q.

Every design is checked by simulating the finished ladder against the transfer function
it was built from; the tests do the same.

## References

* G. L. Matthaei, L. Young, E. M. T. Jones, *Microwave Filters, Impedance-Matching
  Networks, and Coupling Structures* (prototype values, coupled resonators).
* A. I. Zverev, *Handbook of Filter Synthesis* (synthesis, tables).
* R. J. Cameron, "General coupling matrix synthesis methods for Chebyshev filtering
  functions", IEEE MTT, 1999 (generalized Chebyshev recursion).
* R. Saal, E. Ulbrich, "On the design of filters by synthesis", IRE Trans. CT, 1958
  (zero shifting, minimum-inductor bandpass).
* F. Carassa, "Band-pass filters having quasi-symmetrical attenuation and group-delay
  characteristics", Alta Frequenza, 1961 (zero ratio for symmetric bandpass).
* S. B. Cohn, "Direct-coupled-resonator filters", Proc. IRE, 1957.
* G. Szentirmai, S/FILSYN manuals (workflow, PLACER, examples) — see `_ref/sfilsyn`.
* R. Rhea, *HF Filter Design and Computer Simulation*.

## Contributions

VektorFIL is provided as-is.  Issues, feature requests and pull requests are not accepted.
You are welcome to fork it and change it in any way the GPLv3 allows.

### Translation contributions

Translation improvements and new languages are welcome contributions. The English strings
remain the source in the code; translations are kept as Qt catalogues in
`vektorfil/translations/`. The following translations are included in this repository:

* **简体中文 (`zh_CN`)** — interface, plot context menus and user guide. Translated by **akako**, with assistance from DeepSeek.

To improve a translation or add a language, follow the workflow in
[docs/i18n.md](docs/i18n.md): edit the `.ts` catalogue, run
`python tools/update_translations.py`, and include both the `.ts` and compiled `.qm` files.
When you share a translation, add your name (or the translator's name) and the language to
the list above so the contribution is credited.

## License

Copyright (C) 2026 Pieter Ibelings

VektorFIL is free software: you can redistribute it and/or modify it under the terms of the
GNU General Public License as published by the Free Software Foundation, either version 3 of
the License, or (at your option) any later version.  It is distributed in the hope that it
will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the [LICENSE](LICENSE) file.

Third-party libraries keep their own licenses: PySide6 / Qt (LGPLv3), numpy, scipy and
mpmath (BSD), pyqtgraph (MIT).

