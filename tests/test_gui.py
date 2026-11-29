"""Smoke tests for the window. Skipped when there is no display / tkinter."""

import time

import pytest

tk = pytest.importorskip("tkinter")

from account_cleaner import gui  # noqa: E402
from account_cleaner.theme import DARK, LIGHT  # noqa: E402

from conftest import FakeBackend, FakeClient  # noqa: E402


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    r.withdraw()
    yield r
    r.destroy()


def _wait(root, app, timeout=5.0):
    end = time.time() + timeout
    while app.busy and time.time() < end:
        root.update()
        time.sleep(0.02)
    for _ in range(10):  # let the "done" event be handled
        root.update()
        time.sleep(0.02)
    assert not app.busy


def _app(root, record, **kw):
    backend = FakeBackend(record)
    app = gui.App(root, backend, kw.pop("client", FakeClient()), LIGHT, poll=False,
                  check_updates=False)
    return app, backend


def test_status_badges_follow_the_registry(root, record):
    app, _ = _app(root, record)
    for _ in range(20):
        root.update()
        time.sleep(0.02)
    assert app.exists is True
    assert app.b_clean._enabled


def test_clean_button_stays_enabled_even_without_a_record(root):
    app, _ = _app(root, None)
    for _ in range(20):
        root.update()
        time.sleep(0.02)
    assert app.exists is False
    assert app.b_clean._enabled  # never blocked by a (possibly stale) status


def test_page_scrolls_when_window_is_small(root, record):
    app, _ = _app(root, record)
    root.geometry("560x300")
    root.deiconify()
    for _ in range(20):
        root.update()
        time.sleep(0.02)
    first, last = app.canvas.yview()
    assert last < 1.0  # content taller than the window
    app.canvas.yview_scroll(1, "pages")
    root.update()
    assert app.canvas.yview()[0] > first


def test_clean_flow_deletes_record(root, record, monkeypatch, tmp_path):
    monkeypatch.setattr(gui, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(gui, "default_backup_dir", lambda: tmp_path)
    monkeypatch.setattr("account_cleaner.core.default_backup_dir", lambda: tmp_path)
    app, backend = _app(root, record)
    app.on_clean()
    _wait(root, app)
    assert backend.values is None
    assert list(tmp_path.glob("netcontrolport-*.reg"))
    assert "finished (success)" in app.text.get("1.0", "end")


def test_declined_confirmation_changes_nothing(root, record, monkeypatch):
    monkeypatch.setattr(gui, "confirm", lambda *a, **k: False)
    app, backend = _app(root, record)
    app.on_clean()
    assert not app.busy and backend.values == record


def test_dry_run_changes_nothing(root, record):
    app, backend = _app(root, record)
    app.dry_var.set(True)
    app.on_clean()
    _wait(root, app)
    assert backend.values == record


def test_failure_is_reported_and_ui_recovers(root, record, monkeypatch, tmp_path):
    monkeypatch.setattr(gui, "confirm", lambda *a, **k: True)
    app, backend = _app(root, record)
    backend.fail_export = True
    app.backup_var.set(True)
    monkeypatch.setattr("account_cleaner.core.default_backup_dir", lambda: tmp_path)
    app.on_clean()
    _wait(root, app)
    assert backend.values == record  # nothing deleted without a backup
    assert "finished (failed)" in app.text.get("1.0", "end")
    assert app.b_open._enabled  # buttons are usable again


def test_theme_toggle_recolors_widgets(root, record):
    app, _ = _app(root, record)
    assert app.style.theme is LIGHT
    app.toggle_theme()
    assert app.style.theme is DARK
    assert app.text.cget("bg") == DARK.card
    assert app.theme_btn._text == "Light"
    app.toggle_theme()
    assert app.text.cget("bg") == LIGHT.card


def test_update_banner_appears_for_newer_release(root, record):
    from account_cleaner import updater

    app, _ = _app(root, record)
    assert not app.update_card.winfo_ismapped()
    app._apply_update(updater.Release("99.0.0", "http://x/a.exe", None), None)
    root.update()
    assert app.release.version == "99.0.0"
    assert "99.0.0" in app.update_title.cget("text")


def test_update_check_failure_is_only_logged(root, record):
    app, _ = _app(root, record)
    app._apply_update(None, "Could not check for updates: offline")
    assert app.release is None
    assert "offline" in app.text.get("1.0", "end")


def _pump(root, n=10):
    for _ in range(n):
        root.update()
        time.sleep(0.01)


def _settle(root, app, timeout=3.0):
    """Pump until scroll region and window size stop changing (the OS applies geometry late)."""
    last, stable, end = None, 0, time.time() + timeout
    while app.canvas.winfo_height() > 420 and time.time() < end:  # geometry not applied yet
        _pump(root, 2)
    while stable < 8 and time.time() < end:
        _pump(root, 2)
        now = (app.canvas.cget("scrollregion"), app.canvas.winfo_height())
        stable = stable + 1 if now == last else 0
        last = now


def test_mouse_wheel_scrolls_the_page(root, record):
    app, _ = _app(root, record)
    root.geometry("560x300+0+0")
    root.deiconify()
    _pump(root, 20)
    assert app.canvas.yview()[0] == 0.0
    event = type("E", (), {"delta": -120, "num": 0, "x_root": 0, "y_root": 0})()
    app._wheel(event)
    _pump(root)
    assert app.canvas.yview()[0] > 0.0
    up = type("E", (), {"delta": 120, "num": 0, "x_root": 0, "y_root": 0})()
    for _ in range(5):
        app._wheel(up)
    _pump(root)
    assert app.canvas.yview()[0] == 0.0


def test_wheel_over_log_falls_through_to_the_page(root, record):
    app, _ = _app(root, record)
    root.geometry("560x300+0+0")
    root.deiconify()
    _pump(root, 20)
    x, y = app.text.winfo_rootx() + 2, app.text.winfo_rooty() + 2
    app.canvas.yview_moveto(1.0)
    _pump(root)
    # the log is short, so it can't scroll: the page must take the wheel
    before = app.canvas.yview()[0]
    ev = type("E", (), {"delta": 120, "num": 0, "x_root": x, "y_root": y})()
    app._wheel(ev)
    _pump(root)
    assert app.canvas.yview()[0] < before


def test_keyboard_scrolling(root, record):
    app, _ = _app(root, record)
    root.geometry("560x300+0+0")
    root.deiconify()
    _settle(root, app)
    app._scroll_by(1e6)
    _pump(root)
    info = (app.canvas.cget("scrollregion"), app.canvas.winfo_height(), app.canvas.yview(),
            app._scroll_goal, app._scrolling, app.shell.winfo_reqheight(), root.geometry())
    assert app.canvas.yview()[1] == pytest.approx(1.0, abs=0.01), info
    app._scroll_by(-1e6)
    _pump(root)
    assert app.canvas.yview()[0] == 0.0


def test_alert_wipes_in_and_out(root, record):
    app, _ = _app(root, record)
    root.deiconify()
    app.show_alert("ok", "Done", "text")
    _pump(root)
    assert app.alert.winfo_ismapped()
    app._hide_alert(app._alert_gen)
    _pump(root)
    assert not app.alert.winfo_ismapped()


def test_animations_really_animate(root, record):
    app, _ = _app(root, record)
    app.style.animations = True
    sw = app.dry_var  # toggled through its Switch
    switch = [w for w in app.shell.winfo_children()][0]  # noqa: F841 (layout smoke)
    btn = app.b_clean
    btn._set(hover=True)
    assert 0.0 <= btn._hv < 1.0  # mid-flight right after the event
    end = time.time() + 1
    while btn._hv < 1.0 and time.time() < end:
        root.update()
        time.sleep(0.01)
    assert btn._hv == 1.0
    app.style.animations = False
    btn._set(hover=False)
    assert btn._hv == 0.0  # instant when animations are off
