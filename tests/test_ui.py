"""Headless smoke test: the whole workflow through the real widgets, with the stand-in face engine."""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from conftest import FakeEngine
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def pump(app, secs=0.2):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def test_full_workflow(qapp, db, library, tmp_path, monkeypatch):
    from pk.ui.main_window import MainWindow, apply_theme
    from pk.ui import common
    from pk import people, review, boards
    qapp.setStyle("Fusion"); apply_theme(qapp)
    monkeypatch.setattr(common, "confirm", lambda *a, **k: True)
    import pk.ui.pages_a as pa, pk.ui.pages_b as pb, pk.ui.board_editor as be
    for m in (pa, pb, be):
        monkeypatch.setattr(m, "confirm", lambda *a, **k: True)
        monkeypatch.setattr(m, "info", lambda *a, **k: None)
        monkeypatch.setattr(m, "error", lambda p, t, msg, *a: (_ for _ in ()).throw(AssertionError(f"error dialog: {t}: {msg}")))
    w = MainWindow(db, FakeEngine())
    w.show()
    imp = w.pages["Import"]
    db.q("INSERT INTO roots(path) VALUES(?)", (library,)); db.commit(); imp.refresh()
    imp.start()
    t0 = time.time()
    while imp.job and time.time() - t0 < 60:
        pump(qapp, 0.1)
    assert db.one("SELECT COUNT(*) c FROM photos WHERE stage=2")["c"] == 16
    w.go("Review"); pump(qapp)
    rv = w.pages["Review"]
    assert rv.model.rowCount() > 0
    rv.grid.selectAll(); rv.on_select(); pump(qapp, 0.1)
    rv.view.setCurrentText("Ready to approve"); rv.approve_all(); pump(qapp)
    w.grab().save(str(tmp_path / "review.png"))
    w.go("People"); pump(qapp)
    pp = w.pages["People"]
    assert pp.lst.count() >= 2
    pp.lst.setCurrentRow(0); pp.name.setText("Alice"); pp.rename(); pump(qapp)
    pp.grid.selectAll(); pp.update_buttons(); pp.confirm_sel(); pump(qapp)
    w.grab().save(str(tmp_path / "people.png"))
    assert db.one("SELECT name FROM people WHERE name='Alice'")
    w.go("Library"); lib = w.pages["Library"]; pump(qapp)
    lib.q.setText("Alice"); lib.load()
    assert lib.model.rowCount() >= 3
    lib.grid.selectAll(); lib.on_select()
    w.go("Export"); ex = w.pages["Export"]; pump(qapp)
    ex.dest.setText(str(tmp_path / "exported")); ex.preview()
    assert ex.go_b.isEnabled() and ex.tree.topLevelItemCount() >= 1
    w.grab().save(str(tmp_path / "export.png"))
    ex.start(); t0 = time.time()
    while ex.job and time.time() - t0 < 30:
        pump(qapp, 0.1)
    pump(qapp)
    assert os.path.isdir(str(tmp_path / "exported" / "People" / "Alice"))
    bp = w.pages["Vision boards"]
    ids = [r["id"] for r in db.all("SELECT id FROM photos WHERE decision='include' LIMIT 5")]
    w.make_board(ids); pump(qapp, 0.5)
    ed = bp.editor
    first = next(iter(ed.items.values()))
    first.setSelected(True); ed.on_selection()
    before = first.d["x"]
    ed.nudge(25, 0); assert first.d["x"] == before + 25
    ed.s_rot.setValue(20); ed.s_zoom.setValue(180)
    ed.add_text(); n = len(ed.board["items"])
    ed.do_undo(); assert len(ed.board["items"]) == n - 1
    ed.do_redo(); assert len(ed.board["items"]) == n
    pump(qapp, 1.2)
    saved = boards.load(db, ed.bid)
    assert len(saved["items"]) == n
    w.grab().save(str(tmp_path / "board.png"))
    ed.close_editor(); pump(qapp)
    w.go("Privacy"); pump(qapp)
    w.close()
    import shutil; shutil.copytree(tmp_path, "/tmp/uishots", dirs_exist_ok=True) if os.path.isdir("/tmp") else None


def test_quick_naming(qapp, db, library, monkeypatch):
    from pk.ui.main_window import MainWindow, apply_theme
    from pk.ui.quick import NamePeopleDialog
    from pk import scan, review, people
    apply_theme(qapp)
    s = scan.Scanner(db, FakeEngine()); db.q("INSERT INTO roots(path) VALUES(?)", (library,)); db.commit(); s.run([library]); review.recompute(db); review.approve_unflagged(db); people.assign_pending(db)
    w = MainWindow(db, FakeEngine()); w.show()
    d = NamePeopleDialog(w)
    assert d.queue, "there should be groups waiting for a name"
    first = d.queue[0]
    d.name.setText("Alice"); d.save_name()
    assert db.one("SELECT name FROM people WHERE id=?", (first,))["name"] == "Alice"
    if d.stack.currentIndex() == 0:  # a second group: giving it the same name joins them
        d.name.setText("alice"); n = len(d.queue); d.save_name()
        assert db.one("SELECT COUNT(*) c FROM people WHERE lower(name)='alice'")["c"] == 1
    d.finish(); assert d.stack.currentIndex() == 2


def test_settings_backup_card(qapp, db, library):
    from pk.ui.main_window import MainWindow
    from pk import backup
    w = MainWindow(db, None)
    page = w.pages["Settings"]
    page.backup_now()
    assert page.bk_list.count() >= 1 and page.bk_list.currentData()
    assert len(backup.listing()) >= 1


def test_four_menu_entries_and_sub_screens(qapp, db, library):
    from pk.ui.main_window import MainWindow, MAIN, PARENT, NAMES
    w = MainWindow(db, None)
    assert w.side.count() == 4 and MAIN == ["Library", "People", "Vision boards", "Settings"]
    for name in NAMES:  # every screen can still be opened, nothing was lost
        w.go(name)
        assert w.current == name
        assert MAIN[w.side.currentRow()] == PARENT.get(name, name)
    w.show_progress("Scanning: 5 of 10", 5, 10)
    assert not w.progress.isHidden()
    w.show_progress("", 0, 0)
    assert w.progress.isHidden()
    lib = w.pages["Library"]; lib.refresh()
    assert lib.months.count() >= 1


def test_missing_face_pictures_are_made_in_background(qapp, db, library):
    import glob, time
    from pk.ui.common import FaceModel
    from pk.paths import sub
    from pk import scan, review, people
    from conftest import FakeEngine
    db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (library,)); db.commit()
    scan.Scanner(db, FakeEngine()).run([library]); review.recompute(db); review.auto_sort(db); people.assign_pending(db)
    for f in glob.glob(str(sub("faces") / "*.jpg")):
        os.remove(f)  # like a catalog made by an older version
    ids = [r["id"] for r in db.all("SELECT id FROM faces LIMIT 10")]
    m = FaceModel(db); m.set_ids(ids)
    t = time.time(); m.data(m.index(0), Qt.DecorationRole)
    assert time.time() - t < 0.2  # drawing never opens a photo
    for _ in range(100):
        qapp.processEvents(); time.sleep(0.05)
        if all(os.path.exists(str(sub("faces") / f"{i}.jpg")) for i in ids):
            break
    assert all(os.path.exists(str(sub("faces") / f"{i}.jpg")) for i in ids)
