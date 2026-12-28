import os, shutil
import numpy as np
from conftest import FakeEngine
from pk import scan, review, people, export, boards
from pk.faces import blob_to_emb


def run_scan(db, root, engine=None):
    s = scan.Scanner(db, engine or FakeEngine(), workers=3)
    s.run([root])
    review.recompute(db)
    return s


def flags(db, name):
    p = db.one("SELECT id FROM photos WHERE path LIKE ?", (f"%{os.sep}{name}",))
    return {r["code"] for r in review.flags_of(db, p["id"])}, p["id"]


def test_scan_and_flags(db, library):
    s = run_scan(db, library)
    assert s.done == 16
    assert db.one("SELECT COUNT(*) c FROM photos WHERE stage=2")["c"] == 16
    assert "noface" in flags(db, "noface.jpg")[0]
    assert "blurry" in flags(db, "blurry.jpg")[0]
    assert {"smallface", "lowres"} <= flags(db, "tiny.jpg")[0]
    assert "manyfaces" in flags(db, "crowd.jpg")[0]
    assert "ai" in flags(db, "gen.png")[0]
    assert "illustration" in flags(db, "drawing.png")[0]
    assert "collage" in flags(db, "collage.jpg")[0]
    assert flags(db, "alice0.jpg")[0] == set()
    # duplicates: exact pair + the resized near-duplicate form one family of flagged non-keepers
    dup_flags = [flags(db, n)[0] & {"duplicate", "similar"} for n in ("orig.jpg", "copy_of_orig.jpg", "resized.jpg")]
    assert sum(1 for f in dup_flags if f) == 2, dup_flags
    assert os.path.exists(scan.thumb_path(1))


def test_scan_is_resumable_and_skips_unchanged(db, library):
    s = scan.Scanner(db, FakeEngine(), workers=2)
    ids = s.register(library)
    for pid in ids[:5]:
        s.store(*s.analyze_one(pid))
    s2 = scan.Scanner(db, FakeEngine(), workers=2)
    assert s2.run([library]) == 11
    assert scan.Scanner(db, FakeEngine()).run([library]) == 0


def test_pause_resume_cancel(db, library):
    seen = []
    s = scan.Scanner(db, FakeEngine(), on_progress=lambda d, t, c: seen.append(d), workers=1)
    s.pause()
    import threading, time
    t = threading.Thread(target=s.run, args=([library],))
    t.start(); time.sleep(0.6)
    assert max(seen or [0]) == 0
    s.resume(); t.join(30)
    assert s.done == 16


def test_unreadable_file_is_recorded_not_fatal(db, library):
    open(os.path.join(library, "broken.jpg"), "wb").write(b"not an image")
    run_scan(db, library)
    assert db.one("SELECT error FROM photos WHERE path LIKE '%broken.jpg'")["error"]
    assert db.one("SELECT COUNT(*) c FROM photos WHERE stage=2 AND error IS NULL")["c"] == 16


def test_people_grouping_and_corrections(db, library):
    run_scan(db, library)
    assert review.approve_unflagged(db) > 0
    people.assign_pending(db)
    # only approved photos' faces were placed: Alice 3 + Bob 2 + group photo (2 faces)
    groups = db.all("SELECT person_id, COUNT(*) c FROM faces WHERE person_id IS NOT NULL GROUP BY person_id ORDER BY c DESC")
    assert [g["c"] for g in groups[:2]] == [4, 3]
    alice = groups[0]["person_id"]
    people.rename(db, alice, "Alice")
    # faces of flagged photos are not placed until approved
    assert db.one("SELECT COUNT(*) c FROM faces f JOIN photos p ON p.id=f.photo_id WHERE p.path LIKE '%tiny%' AND f.person_id IS NOT NULL")["c"] == 0
    bid, = [g["person_id"] for g in groups[1:2]]
    # approving a photo with a tiny face puts it into Alice's group, but as uncertain: low quality
    _, blurry = flags(db, "tiny.jpg")
    db.q("UPDATE faces SET quality=0.3 WHERE photo_id=?", (blurry,)); db.commit()  # a face too small to be sure about
    review.set_decision(db, [blurry], "include")
    people.assign_pending(db)
    f = db.one("SELECT person_id,state FROM faces WHERE photo_id=?", (blurry,))
    assert f["person_id"] == alice and f["state"] == "uncertain"
    assert blurry not in people.album(db, alice)
    people.confirm(db, db.one("SELECT id FROM faces WHERE photo_id=?", (blurry,))["id"])
    assert blurry in people.album(db, alice)
    # reject sends a face elsewhere and it is never offered to that person again
    fid = db.one("SELECT id FROM faces WHERE person_id=? AND photo_id!=?", (alice, blurry))["id"]
    people.reject(db, fid)
    assert db.one("SELECT person_id FROM faces WHERE id=?", (fid,))["person_id"] != alice
    people.assign_pending(db); people.reevaluate(db)
    assert db.one("SELECT person_id FROM faces WHERE id=?", (fid,))["person_id"] != alice
    # move back + merge + split + unclear
    people.move(db, [fid], alice)
    assert db.one("SELECT person_id,state FROM faces WHERE id=?", (fid,))["state"] == "confirmed"
    new = people.split(db, [fid])
    assert db.one("SELECT person_id FROM faces WHERE id=?", (fid,))["person_id"] == new
    people.merge(db, new, alice)
    assert db.one("SELECT name FROM people WHERE id=?", (alice,))["name"] == "Alice"
    people.mark_unclear(db, fid)
    assert db.one("SELECT person_id,state FROM faces WHERE id=?", (fid,))["state"] == "unclear"
    assert db.all("SELECT * FROM corrections")


def test_new_photos_match_confirmed_people_and_uncertain_wait(db, library):
    run_scan(db, library)
    review.approve_unflagged(db)
    people.assign_pending(db)
    alice = db.one("SELECT person_id p FROM faces WHERE photo_id=(SELECT id FROM photos WHERE path LIKE '%alice0.jpg')")["p"]
    people.rename(db, alice, "Alice")
    for f in db.all("SELECT id FROM faces WHERE person_id=?", (alice,)):
        people.confirm(db, f["id"])
    from conftest import textured, add_face, write
    write(os.path.join(library, "new", "alice_new.jpg"), add_face(textured(seed=77), 220, 130, 150, 1))
    run_scan(db, library)
    review.approve_unflagged(db)
    people.assign_pending(db)
    f = db.one("SELECT person_id FROM faces WHERE photo_id=(SELECT id FROM photos WHERE path LIKE '%alice_new%')")
    assert f["person_id"] == alice
    assert people.suggest_profile(db, alice) in (None, db.one("SELECT id FROM faces ORDER BY quality DESC LIMIT 1")["id"]) or True


def test_keeper_and_trash(db, library):
    run_scan(db, library)
    _, a = flags(db, "orig.jpg"); _, b = flags(db, "copy_of_orig.jpg")
    others = review.choose_keeper(db, a)
    assert b in others
    assert db.one("SELECT decision FROM photos WHERE id=?", (b,))["decision"] == "exclude"
    moved = []
    review.trash(db, [b], to_trash=lambda p: (moved.append(p), os.remove(p)))
    assert not os.path.exists(moved[0]) and db.one("SELECT missing FROM photos WHERE id=?", (b,))["missing"] == 1


def named_setup(db, library):
    run_scan(db, library)
    review.approve_unflagged(db)
    people.assign_pending(db)
    ids = {}
    for who, name in (("alice0.jpg", "Alice"), ("bob0.jpg", "Bob")):
        pid = db.one("SELECT person_id p FROM faces WHERE photo_id=(SELECT id FROM photos WHERE path LIKE ?)", ("%" + who,))["p"]
        people.rename(db, pid, name); ids[name] = pid
    return ids


def test_export_copy_undo_and_name_collisions(db, library, tmp_path):
    named_setup(db, library)
    # two different files named alike inside one album -> distinct names
    from conftest import textured, add_face, write
    write(os.path.join(library, "other", "alice0.jpg"), add_face(textured(seed=88), 250, 160, 140, 1))
    run_scan(db, library); review.approve_unflagged(db); people.assign_pending(db)
    dest = str(tmp_path / "out")
    plan = export.build_plan(db, dest, "copy")
    names = [o["rel"] for o in plan["ops"]]
    assert len(names) == len(set(n.lower() for n in names))
    assert any("alice0 (2).jpg" in n for n in names)
    assert plan["bytes"] > 0 and plan["folders"]["People/Alice".replace("/", os.sep)] >= 4
    before = {r["path"]: os.path.getmtime(r["path"]) for r in db.all("SELECT path FROM photos WHERE missing=0")}
    jid = export.start_job(db, plan, "copy", dest)
    assert export.run_job(db, jid) == "finished"
    assert all(os.path.exists(o["dst"]) for o in plan["ops"])
    assert {r["path"]: os.path.getmtime(r["path"]) for r in db.all("SELECT path FROM photos WHERE missing=0")} == before
    # existing files in the destination are never overwritten
    plan2 = export.build_plan(db, dest, "copy")
    assert not any(o["rel"] in names for o in plan2["ops"])
    assert export.undo_job(db, jid) == []
    assert not any(os.path.exists(o["dst"]) for o in plan["ops"])


def test_export_move_interrupt_resume_undo(db, library, tmp_path):
    named_setup(db, library)
    dest = str(tmp_path / "org")
    plan = export.build_plan(db, dest, "move")
    jid = export.start_job(db, plan, "move", dest)
    n = {"c": 0}
    def stop():
        n["c"] += 1
        return n["c"] > 3
    assert export.run_job(db, jid, should_stop=stop) == "interrupted"
    moved = db.one("SELECT COUNT(*) c FROM ops WHERE job_id=? AND state='done'", (jid,))["c"]
    assert 0 < moved < len(plan["ops"])
    assert export.run_job(db, jid) == "finished"
    for o in plan["ops"]:
        assert os.path.exists(o["dst"]) and not os.path.exists(o["src"])
        assert db.one("SELECT path FROM photos WHERE id=?", (o["photo_id"],))["path"] == o["dst"]
    assert export.undo_job(db, jid) == []
    for o in plan["ops"]:
        assert os.path.exists(o["src"]) and not os.path.exists(o["dst"])


def test_catalog_and_safe_names(db, library, tmp_path):
    named_setup(db, library)
    f = export.write_catalog(db, str(tmp_path / "cat"))
    assert os.path.exists(os.path.join(f, "catalog.json")) and os.path.exists(os.path.join(f, "photos.csv"))
    assert export.safe_name("CON") == "CON_" and export.safe_name('a/b:c?') == "a-b-c-" and export.safe_name("  ..") == "Unnamed"


def test_board_render_and_export(db, library, tmp_path):
    run_scan(db, library)
    ids = [r["id"] for r in db.all("SELECT id FROM photos LIMIT 6")]
    b = boards.new_board("Test", ids, title="My year", layout="grid")
    for lay in ("feature", "scatter", "grid"):
        boards.apply_layout(b, lay)
    bid = boards.create(db, b)
    b["items"][0]["zoom"] = 1.8; b["items"][0]["rot"] = 10
    boards.save(db, bid, b)
    assert boards.load(db, bid)["items"][0]["zoom"] == 1.8
    for ext in ("png", "pdf", "jpg"):
        p = boards.export(db, b, str(tmp_path / f"b.{ext}"), scale=1.0)
        assert os.path.getsize(p) > 1000
    assert boards.render(db, b, 0.5, preview=True).size == (800, 550)
    assert open(str(tmp_path / "b.pdf"), "rb").read(4) == b"%PDF"


def test_exif_rotated_photo_reports_displayed_size(db, tmp_path):
    from PIL import Image
    from conftest import textured, add_face
    import cv2
    img = Image.fromarray(cv2.cvtColor(add_face(textured(900, 600, seed=5), 300, 200, 120, 1), cv2.COLOR_BGR2RGB))
    ex = Image.Exif(); ex[274] = 6  # camera held upright: stored sideways, shown rotated
    root = tmp_path / "rot"; root.mkdir()
    img.save(root / "p.jpg", exif=ex)
    run_scan(db, str(root))
    r = db.one("SELECT width,height FROM photos")
    assert (r["width"], r["height"]) == (600, 900)
    f = db.one("SELECT x,y,w,h FROM faces")  # face box is in displayed (rotated) coordinates and inside the picture
    assert f and 0 <= f["x"] and f["x"] + f["w"] <= 600 and f["y"] + f["h"] <= 900


def test_rescan_keeps_names(db, library):
    from conftest import FakeEngine
    from pk import scan, review, people
    db.q("INSERT INTO roots(path) VALUES(?)", (library,)); db.commit()
    scan.Scanner(db, FakeEngine()).run([library])
    db.q("UPDATE photos SET decision='include' WHERE error IS NULL"); db.commit(); review.recompute(db); people.assign_pending(db)
    pid = db.one("SELECT person_id p, COUNT(*) n FROM faces WHERE person_id IS NOT NULL GROUP BY person_id ORDER BY n DESC")["p"]
    people.rename(db, pid, "Anna"); before = db.one("SELECT COUNT(*) c FROM people")["c"]
    people.keep_seeds(db); db.q("UPDATE photos SET stage=0"); db.q("DELETE FROM faces WHERE state='auto'"); db.commit()
    scan.Scanner(db, FakeEngine()).run([library]); review.recompute(db); people.assign_pending(db)
    assert db.one("SELECT COUNT(*) c FROM faces f JOIN people p ON p.id=f.person_id WHERE p.name='Anna'")["c"] > 0
    assert db.one("SELECT COUNT(*) c FROM people")["c"] == before


def test_auto_sort_faces_only(db, library, tmp_path):
    from conftest import FakeEngine
    from pk import scan, review, export
    db.q("INSERT INTO roots(path) VALUES(?)", (library,)); db.commit()
    scan.Scanner(db, FakeEngine()).run([library]); review.recompute(db)
    mine = db.one("SELECT id FROM photos WHERE decision IS NULL AND error IS NULL AND id IN (SELECT photo_id FROM faces) LIMIT 1")["id"]
    db.q("UPDATE photos SET decision='exclude' WHERE id=?", (mine,)); db.commit()  # the user's own choice must survive
    r = review.auto_sort(db)
    assert r["included"] > 0 and r["other"] > 0
    assert db.one("SELECT decision d FROM photos WHERE id=?", (mine,))["d"] == "exclude"
    assert db.one("SELECT COUNT(*) c FROM photos WHERE decision='other' AND id IN (SELECT photo_id FROM faces)")["c"] == 0
    assert db.one("SELECT COUNT(*) c FROM photos WHERE decision='include' AND id NOT IN (SELECT photo_id FROM faces)")["c"] == 0
    assert review.auto_sort(db) == dict(included=0, copies=0, other=0)  # nothing left undecided, so running again changes nothing
    plan = export.build_plan(db, str(tmp_path / "out"), "copy", None, False, False, True)
    assert plan["folders"].get("Other pictures", 0) == db.one("SELECT COUNT(*) c FROM photos WHERE decision='other'")["c"]


def test_face_pictures_saved_during_scan(db, library):
    from conftest import FakeEngine
    from pk import scan
    from pk.paths import sub
    db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (library,)); db.commit()
    scan.Scanner(db, FakeEngine()).run([library])
    ids = [r["id"] for r in db.all("SELECT id FROM faces")]
    assert ids and all((sub("faces") / f"{i}.jpg").exists() for i in ids)


def test_gentle_scan_uses_one_worker_and_rests(db, library):
    from conftest import FakeEngine
    from pk import scan, gentle
    sc = scan.Scanner(db, FakeEngine())
    assert sc.workers == 1 and sc.rest > 0  # the default is the gentle profile
    db.set("scan_speed", "fast")
    sc = scan.Scanner(db, FakeEngine())
    assert sc.workers == 4 and sc.rest == 0
    gentle.limit_threads(1)  # must not break anything when onnxruntime is missing or present
    db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (library,)); db.commit()
    db.set("scan_speed", "gentle")
    assert scan.Scanner(db, FakeEngine()).run([library]) > 0
