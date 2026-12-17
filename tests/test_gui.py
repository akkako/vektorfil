"""Smoke test of the GUI: the window builds and designs a filter (runs off-screen)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


def wait_for(app, condition, timeout=60.0):
    """Process Qt events until condition() is true (used for background jobs)."""
    from PySide6.QtCore import QEventLoop
    t0 = time.time()
    while not condition() and time.time() - t0 < timeout:
        app.processEvents(QEventLoop.AllEvents, 50)
        time.sleep(0.02)
    return condition()


def test_window_designs_a_filter():
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    app.processEvents()
    # Forward synthesis is manual: opening the window and changing inputs must not
    # produce a circuit.
    assert w.result is None
    assert not w.reverse_btn.isEnabled()
    assert w.forward_btn.text() == "Forward Design"
    w.forward_btn.click()
    assert wait_for(app, lambda: w.result is not None and not w._designing)
    assert w.result is not None, w.statusBar().currentMessage()
    assert w.result.spec.ftype == "Lowpass"
    # switch to a coupled bandpass with edge correction off
    first = w.result
    w.select(ftype="Bandpass", circuit="Shunt resonators, capacitive coupling")
    w.chk_edges.setChecked(False)
    app.processEvents()
    time.sleep(0.25)
    app.processEvents()
    assert w.result is first, "changing inputs must not start Forward Design"
    w.forward_btn.click()
    assert wait_for(app, lambda: w.result is not first and not w._designing)
    assert w.result.spec.subtype == "Shunt resonators, capacitive coupling"
    assert not w.result.spec.edge_correct
    # the live order estimate is still filled in automatically
    assert "Chebyshev" in w.l_est.text()
    w.close()


def test_window_features(tmp_path):
    """Stepped mask, markers, time domain, Monte Carlo and a design file round trip."""
    from PySide6.QtCore import QEventLoop

    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()

    def wait(cond, t=60):
        t0 = time.time()
        while not cond() and time.time() - t0 < t:
            app.processEvents(QEventLoop.AllEvents, 50)
            time.sleep(0.02)
        return cond()

    def designed():
        first = w.result
        w.forward_btn.click()
        return wait(lambda: w.result is not first and not w._designing)

    w.forward_btn.click()
    assert wait(lambda: w.result is not None and not w._designing)
    w.select(ftype="Lowpass", approximation="Elliptic")
    w.c_espec.setCurrentIndex(2)                      # stepped mask
    w.s_order.setValue(7)
    w.e_mask.setText("125-200:40, 200-:50")
    assert designed()
    assert w.result.info["mask_margin_db"] > 0
    w.markers = [100e6, 150e6]
    w._draw_markers()
    assert "150 MHz" in w.mark_box.textItem.toPlainText()
    w.tabs.setCurrentWidget(w.plot_td)                # time domain is computed on demand
    app.processEvents()
    assert len(w.c_step.getData()[0]) > 10
    w.mc_tab.s_runs.setValue(20)
    w.mc_tab.run()
    assert wait(lambda: w.mc_tab.result is not None)
    path = tmp_path / "d.vfil"
    w._write_design(path)
    spec = w.spec()
    w.select(ftype="Bandpass", approximation="Chebyshev")
    w.load_design(path)
    assert w.spec() == spec and w.markers == [100e6, 150e6]
    assert w.result is not None and w._result_mode == "forward"
    w.close()


def test_markers_outside_the_plot_range_are_dropped():
    from PySide6.QtCore import QEventLoop

    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.forward_btn.click()
    t0 = time.time()
    while (w.result is None or w._designing) and time.time() - t0 < 30:
        app.processEvents(QEventLoop.AllEvents, 50)
        time.sleep(0.02)
    assert w.result is not None
    w.markers = [50e6, 100e6, 5e9]          # the last is far beyond the 100 MHz lowpass plot
    w._replot()
    assert w.markers == [50e6, 100e6]
    assert "5 GHz" not in w.mark_box.textItem.toPlainText()
    w.close()


def test_component_value_selectors_are_split_and_independent():
    from vektorfil.filters import FilterSpec
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        assert w.c_std_l.findData("E12") >= 0 and w.c_std_c.findData("E12") >= 0
        assert w.c_tol_l.findData(10.0) >= 0 and w.c_tol_c.findData(10.0) >= 0
        assert w.c_tol_l.currentData() == w.c_tol_c.currentData() == 5.0
        w.c_std_l.setCurrentIndex(w.c_std_l.findData("E24"))
        w.c_std_c.setCurrentIndex(w.c_std_c.findData("E96"))
        w.c_tol_l.setCurrentIndex(w.c_tol_l.findData(2.0))
        w.c_tol_c.setCurrentIndex(w.c_tol_c.findData(1.0))
        assert w.mc_tab.e_tol_l.value() == 2.0
        assert w.mc_tab.e_tol_c.value() == 1.0
        spec = w.spec()
        assert (spec.std_series_l, spec.std_series_c) == ("E24", "E96")
        assert (spec.std_tol_l, spec.std_tol_c) == (2.0, 1.0)
        assert spec.std_series == "Ideal"       # mixed settings have no legacy single value
        # A file from the old single-selector UI populates both sides.
        w.apply_spec(FilterSpec(shape="Chebyshev", order=5, fc=100e6, std_series="2% (E48)"))
        assert w.c_std_l.currentData() == "E48" and w.c_std_c.currentData() == "E48"
        assert w.c_tol_l.currentData() == 2.0 and w.c_tol_c.currentData() == 2.0
    finally:
        w.close()


def test_manual_edit_waits_for_reverse_and_does_not_snap(monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from vektorfil.gui import filter_window as fw
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        res = w.result
        # Locate an inductor and its clickable column after the schematic has painted.
        w.schematic.repaint()
        app.processEvents()
        index = next(i for i, b in enumerate(res.ladder.branches) if b.kind == "L")
        rect = next(r for r, i in w.schematic._hit_cells if i == index)
        old = float(res.ladder.branches[index].L)
        new = old * 1.23456789

        class FakeEdit:
            def __init__(self, parent, branch, names):
                self.values = {"L": new}

            def exec(self):
                return QDialog.Accepted

        monkeypatch.setattr(fw, "BranchEditDialog", FakeEdit)
        before = w.c_s21.getData()[1].copy()
        before_info = w.info.text()
        x = int(rect.center().x() * w.schematic._hit_scale + w.schematic._hit_ox)
        y = int(rect.center().y() * w.schematic._hit_scale + w.schematic._hit_oy)
        QTest.mouseDClick(w.schematic, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
        app.processEvents()
        assert w.result.ladder.branches[index].L == pytest.approx(new)
        assert w._result_mode == "modified"
        # No automatic recalculation: curves and summary stay exactly as they were.
        assert (w.c_s21.getData()[1] == before).all()
        assert w.info.text() == before_info
        assert w.reverse_btn.isEnabled()

        w.reverse_btn.click()
        assert w._result_mode == "reverse"
        assert w._reverse_report is not None
        # Reverse verification measures the exact schematic value; no E-series repair.
        assert w.result.ladder.branches[index].L == pytest.approx(new)
        f = w._freqs()
        expected = w.result.ladder.response(f)["s21_db"]
        assert (w.c_s21.getData()[1] == expected).all()
        summary = w.info.text()
        assert "Reverse verification" in summary
        for label in ("Band edges", "3 dB frequency", "Passband variation", "Worst passband return loss"):
            assert label in summary
    finally:
        w.close()


def test_reverse_verification_shows_the_elliptic_stopband():
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Elliptic")
        w.c_espec.setCurrentIndex(0)              # elliptic by Amin
        w.e_amin.setValue(60)
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        w.reverse_btn.click()
        assert w._reverse_report is not None
        assert w._reverse_report.stop_freqs and w._reverse_report.stop_atten_db
        summary = w.info.text()
        assert "Stopband attenuation" in summary
    finally:
        w.close()


def test_design_file_keeps_manual_circuit_and_reverse_state(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QDialog

    from vektorfil.gui import filter_window as fw
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    w.forward_btn.click()
    assert wait_for(app, lambda: w.result is not None and not w._designing)
    index = next(i for i, b in enumerate(w.result.ladder.branches) if b.kind == "L")
    new = float(w.result.ladder.branches[index].L) * 0.87654321

    class FakeEdit:
        def __init__(self, parent, branch, names):
            self.values = {"L": new}

        def exec(self):
            return QDialog.Accepted

    monkeypatch.setattr(fw, "BranchEditDialog", FakeEdit)
    w._edit_branch(index)
    assert w._result_mode == "modified"
    edited = tmp_path / "edited.vfil"
    w._write_design(edited)
    w.close()

    reopened = FilterWindow()
    reopened.show()
    try:
        reopened.load_design(edited)
        assert reopened.result is not None
        assert reopened._result_mode == "modified"
        assert reopened.reverse_btn.isEnabled()
        assert reopened.result.ladder.branches[index].L == pytest.approx(new)
        assert "Schematic values modified" in reopened.info.text()
        curve = reopened.c_s21.getData()[0]
        assert curve is None or len(curve) == 0

        reopened.reverse_btn.click()
        assert reopened._result_mode == "reverse"
        assert reopened._reverse_report is not None
        verified = tmp_path / "verified.vfil"
        reopened._write_design(verified)
    finally:
        reopened.close()

    checked = FilterWindow()
    checked.show()
    try:
        checked.load_design(verified)
        assert checked.result is not None
        assert checked._result_mode == "reverse"
        assert checked._reverse_report is not None
        assert checked.result.ladder.branches[index].L == pytest.approx(new)
        assert "Reverse verification" in checked.info.text()
    finally:
        checked.close()


def test_reverse_can_update_the_approximation_family():
    from dataclasses import replace

    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Butterworth", circuit="Shunt element first",
                 single=False)
        w.s_order.setValue(5)
        w.e_fc.setText("100")
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        assert w.result.spec.shape == "Butterworth"

        # Simulate a stored baseline that disagrees with the actual element values.
        w.select(approximation="Bessel", circuit="Shunt element first", single=False)
        w.result.spec = replace(w.result.spec, shape="Bessel")
        app.processEvents()
        w.reverse_btn.click()
        assert w.c_approx.currentData() == "Butterworth"
        assert w.result.spec.shape == "Butterworth"
        assert w.spec().shape == "Butterworth"
        assert w.result.spec.fc == pytest.approx(100e6, rel=1e-4)
        assert w.result.info.get("reverse_spec_updated")
        assert w.result.info.get("reverse_approx_uncertain") is False
        assert "Approximation updated by matching the measured response." in w.info.text()
        assert "Specification fields updated from the current circuit." in w.info.text()
        assert "could not be determined" not in w.info.text()
    finally:
        w.close()


def test_reverse_can_switch_to_a_ripple_approximation():
    from dataclasses import replace

    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Chebyshev", circuit="Shunt element first",
                 single=False)
        w.s_order.setValue(5)
        w.e_fc.setText("100")
        w.e_ripple.setValue(0.1)
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)

        # The stored baseline says Butterworth, but the elements are Chebyshev.
        w.select(approximation="Butterworth", circuit="Shunt element first", single=False)
        w.result.spec = replace(w.result.spec, shape="Butterworth")
        app.processEvents()
        w.reverse_btn.click()
        assert w.c_approx.currentData() == "Chebyshev"
        assert w.result.spec.shape == "Chebyshev"
        assert w.result.spec.ripple_db == pytest.approx(0.1, abs=0.002)
        assert w.e_ripple.value() == pytest.approx(w.result.spec.ripple_db)
        assert w.result.spec.fc == pytest.approx(100e6, rel=1e-4)
        assert w.result.info.get("reverse_approx_changed") is True
        assert "Approximation updated by matching the measured response." in w.info.text()
    finally:
        w.close()


def test_reverse_updates_the_spec_baseline_and_persists_it(tmp_path):
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Chebyshev", circuit="Shunt element first",
                 single=False)
        w.s_order.setValue(5)
        w.e_fc.setText("100")
        w.e_ripple.setValue(0.1)
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        before = w.spec()
        index = next(i for i, b in enumerate(w.result.ladder.branches)
                     if getattr(b, "L", None))
        edited = float(w.result.ladder.branches[index].L) * 1.15
        w.result.ladder.branches[index].L = edited
        app.processEvents()
        assert w.spec().fc == pytest.approx(before.fc)
        assert w.spec().ripple_db == pytest.approx(before.ripple_db)

        w.reverse_btn.click()
        after = w.spec()
        assert not after.fc == pytest.approx(before.fc, rel=1e-4)
        assert not after.ripple_db == pytest.approx(before.ripple_db, rel=1e-4)
        assert after.fc == pytest.approx(w.result.spec.fc)
        assert after.ripple_db == pytest.approx(w.result.spec.ripple_db)
        assert w.e_aa.text() == ""
        assert w.result.ladder.branches[index].L == pytest.approx(edited)
        assert "Specification fields updated from the current circuit." in w.info.text()

        path = tmp_path / "updated.vfil"
        w._write_design(path)
        saved_fc = w.result.spec.fc
        saved_ripple = w.result.spec.ripple_db
    finally:
        w.close()

    reopened = FilterWindow()
    reopened.show()
    try:
        reopened.load_design(path)
        assert reopened.result is not None
        assert reopened._result_mode == "reverse"
        assert reopened.result.spec.fc == pytest.approx(saved_fc)
        assert reopened.result.spec.ripple_db == pytest.approx(saved_ripple)
        assert reopened.e_fc.text() == f"{saved_fc / 1e6:.6g}"
        assert reopened.result.info.get("reverse_spec_updated") is True
        assert "Specification fields updated" in reopened.info.text()
    finally:
        reopened.close()


def test_reverse_spec_inference_ignores_q_but_keeps_it_for_the_response():
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Chebyshev", circuit="Shunt element first",
                 single=False)
        w.s_order.setValue(5)
        w.e_fc.setText("100")
        w.e_ripple.setValue(0.1)
        w.e_ql.setText("50")
        w.e_qc.setText("50")
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        w.reverse_btn.click()
        assert w.result.ladder.q_l == 50 and w.result.ladder.q_c == 50
        assert w.result.spec.q_l == 50 and w.result.spec.q_c == 50
        # The targets describe the lossless prototype; Q is still applied to the
        # measured response and kept as a simulation setting.
        assert w.result.spec.fc == pytest.approx(100e6, rel=1e-3)
        assert w.result.spec.ripple_db == pytest.approx(0.1, rel=1e-3)
        assert "lossless element values" in w.info.text()
        assert w.result.info.get("reverse_spec_updated") is True
    finally:
        w.close()


def test_reverse_reports_an_uncertain_approximation_match(monkeypatch):
    from vektorfil.analysis import identify
    from vektorfil.gui import filter_window as fw
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Butterworth", circuit="Shunt element first",
                 single=False)
        w.s_order.setValue(5)
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)

        def ambiguous(*args, **kwargs):
            return identify.ApproximationMatch(
                best="Chebyshev", chosen="Butterworth", changed=False, uncertain=True,
                errors={"Butterworth": 1.0, "Chebyshev": 0.8, "Bessel": 2.0})

        monkeypatch.setattr(fw.approx_identify, "match_approximation", ambiguous)
        w.reverse_btn.click()
        assert w.c_approx.currentData() == "Butterworth"
        assert w.result.info.get("reverse_approx_uncertain") is True
        assert w.result.info.get("reverse_spec_updated") is True
        summary = w.info.text()
        assert "could not be determined reliably" in summary
        assert "Specification fields updated from the current circuit." in summary
    finally:
        w.close()


def test_reverse_updates_elliptic_amin_and_fs_fields():
    from vektorfil.gui.filter_window import FilterWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = FilterWindow()
    w.show()
    try:
        w.select(ftype="Lowpass", approximation="Elliptic", circuit="Shunt element first",
                 single=False)
        w.c_espec.setCurrentIndex(w.c_espec.findData("Amin"))
        w.s_order.setValue(7)
        w.e_fc.setText("100")
        w.e_amin.setValue(60)
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        index = next(i for i, b in enumerate(w.result.ladder.branches)
                     if getattr(b, "L", None))
        w.result.ladder.branches[index].L = float(w.result.ladder.branches[index].L) * 1.15
        w.reverse_btn.click()
        assert w.result.spec.elliptic_spec == "Amin"
        assert w.result.spec.amin_db != pytest.approx(60.0)
        assert w.e_amin.value() == pytest.approx(w.result.spec.amin_db)

        w.c_espec.setCurrentIndex(w.c_espec.findData("Fs"))
        w.s_order.setValue(6)
        w.e_fs.setText("150")
        w.e_ripple.setValue(0.1)
        w.forward_btn.click()
        assert wait_for(app, lambda: w.result is not None and not w._designing)
        index = next(i for i, b in enumerate(w.result.ladder.branches)
                     if getattr(b, "L", None))
        w.result.ladder.branches[index].L = float(w.result.ladder.branches[index].L) * 1.15
        w.reverse_btn.click()
        assert w.result.spec.elliptic_spec == "Fs"
        assert w.result.spec.fs != pytest.approx(150e6, rel=1e-5)
        assert w.e_fs.text() == f"{w.result.spec.fs / 1e6:.6g}"
    finally:
        w.close()
