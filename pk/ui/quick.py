"""Guided naming, the way Apple and Google Photos do it: the app has already grouped the faces, so you only answer simple questions.
Part 1: 'Who is this?' one group at a time. Part 2: 'Is this <name>?' for look-alikes the app is unsure about."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QStackedWidget, QWidget, QCompleter, QGridLayout, QFrame)
from .. import people
from .common import face_crop_path, round_pixmap

SAMPLE_FACES = 8


def _pm(db, face_id, size):
    try:
        pm = QPixmap(face_crop_path(db, face_id, side=max(size * 2, 200)))
    except Exception:
        pm = QPixmap()
    return pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) if not pm.isNull() else pm


class NamePeopleDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.db = win, win.db
        self.setWindowTitle("Name the people"); self.resize(860, 620); self.setModal(True)
        self.queue = self.unnamed_groups(); self.qi = 0
        self.checks = []; self.ci = 0
        self.stats = dict(named=0, merged=0, yes=0, no=0)
        l = QVBoxLayout(self)
        self.stack = QStackedWidget(); l.addWidget(self.stack)
        self.stack.addWidget(self.build_name_page()); self.stack.addWidget(self.build_check_page()); self.stack.addWidget(self.build_done_page()); self.stack.addWidget(self.build_merge_page())
        QShortcut(QKeySequence("Y"), self, activated=lambda: self.answer("yes"))
        QShortcut(QKeySequence("N"), self, activated=lambda: self.answer("no"))
        QShortcut(QKeySequence("S"), self, activated=lambda: self.answer("unsure"))
        self.next_group()

    # ---------- data ----------
    def unnamed_groups(self):
        rows = self.db.all("""SELECT pe.id, COUNT(f.id) n FROM people pe JOIN faces f ON f.person_id=pe.id
                              WHERE (pe.name IS NULL OR pe.name='') AND f.state!='unclear' GROUP BY pe.id HAVING n>0 ORDER BY n DESC""")
        return [r["id"] for r in rows]

    def uncertain_faces(self):
        return [r["id"] for r in self.db.all("""SELECT f.id FROM faces f JOIN people pe ON pe.id=f.person_id JOIN photos p ON p.id=f.photo_id
                       WHERE f.state='uncertain' AND pe.name IS NOT NULL AND pe.name!='' AND p.decision='include' AND p.missing=0 AND p.hidden=0
                       ORDER BY pe.id, f.sim DESC""")]

    def known_names(self):
        return [r["name"] for r in self.db.all("SELECT name FROM people WHERE name IS NOT NULL AND name!='' ORDER BY name")]

    # ---------- part 1 ----------
    def build_name_page(self):
        w = QWidget(); l = QVBoxLayout(w)
        self.step1 = QLabel(); self.step1.setObjectName("chip"); self.step1.setProperty("kind", "work"); l.addWidget(self.step1, 0, Qt.AlignLeft)
        t = QLabel("Who is this?"); t.setObjectName("h1"); l.addWidget(t)
        self.count1 = QLabel(); self.count1.setObjectName("muted"); l.addWidget(self.count1)
        card = QFrame(); card.setObjectName("statuscard"); g = QGridLayout(card); g.setSpacing(10)
        self.thumbs = []
        for i in range(SAMPLE_FACES):
            lab = QLabel(); lab.setFixedSize(150, 150); lab.setAlignment(Qt.AlignCenter); lab.setStyleSheet("background:#e9f3f2; border-radius:12px;")
            g.addWidget(lab, i // 4, i % 4); self.thumbs.append(lab)
        l.addWidget(card)
        row = QHBoxLayout()
        self.name = QLineEdit(); self.name.setPlaceholderText("Type a name, for example Anna"); self.name.setMinimumHeight(40); self.name.returnPressed.connect(self.save_name)
        self.comp = QCompleter(self.known_names(), self); self.comp.setCaseSensitivity(Qt.CaseInsensitive); self.name.setCompleter(self.comp)
        row.addWidget(self.name, 1); l.addLayout(row)
        self.hint = QLabel("Typing the name of someone you already named joins the two groups.\nPress Enter to save."); self.hint.setObjectName("muted"); l.addWidget(self.hint)
        btns = QHBoxLayout()
        self.save_b = QPushButton("Save and next"); self.save_b.setObjectName("bigbtn"); self.save_b.clicked.connect(self.save_name)
        skip = QPushButton("Skip for now"); skip.clicked.connect(self.skip_group)
        leave = QPushButton("Not a person to keep"); leave.setToolTip("Leave these faces out of all albums"); leave.clicked.connect(self.leave_out)
        stop = QPushButton("Finish later"); stop.clicked.connect(self.finish)
        for b in (self.save_b, skip, leave): btns.addWidget(b)
        btns.addStretch(); btns.addWidget(stop); l.addLayout(btns)
        l.addStretch()
        return w

    def next_group(self):
        while self.qi < len(self.queue):
            pid = self.queue[self.qi]
            if self.db.one("SELECT 1 FROM people WHERE id=? AND (name IS NULL OR name='')", (pid,)):
                break
            self.qi += 1
        if self.qi >= len(self.queue):
            return self.start_checks()
        pid = self.queue[self.qi]; self.cur = pid
        faces = [r["id"] for r in self.db.all("SELECT id FROM faces WHERE person_id=? AND state!='unclear' ORDER BY quality DESC LIMIT ?", (pid, SAMPLE_FACES))]
        n = self.db.one("SELECT COUNT(DISTINCT photo_id) c FROM faces WHERE person_id=? AND state!='unclear'", (pid,))["c"]
        self.sample = faces
        for i, lab in enumerate(self.thumbs):
            if i < len(faces):
                lab.setPixmap(_pm(self.db, faces[i], 150)); lab.show()
            else:
                lab.clear(); lab.hide()
        self.step1.setText(f"Person {self.qi + 1} of {len(self.queue)}")
        self.count1.setText(f"Appears in {n} photo{'s' if n != 1 else ''}. These are the clearest faces.")
        self.name.clear(); self.name.setFocus()
        self.stack.setCurrentIndex(0)

    def save_name(self):
        nm = self.name.text().strip()
        if not nm:
            return
        same = self.db.one("SELECT id FROM people WHERE lower(name)=lower(?) AND id!=?", (nm, self.cur))
        if same:
            people.merge(self.db, self.cur, same["id"]); self.stats["merged"] += 1
        else:
            people.rename(self.db, self.cur, nm); self.stats["named"] += 1
            for f in self.sample[:3]:  # the clearest faces become the examples the app learns this person from
                self.db.q("UPDATE faces SET state='confirmed' WHERE id=?", (f,))
            self.db.commit()
            if self.sample:
                people.set_profile(self.db, self.cur, self.sample[0])
            self.comp.model().setStringList(self.known_names()) if hasattr(self.comp.model(), "setStringList") else None
        people.reevaluate(self.db)
        self.qi += 1; self.next_group()

    def skip_group(self):
        self.qi += 1; self.next_group()

    def leave_out(self):
        for r in self.db.all("SELECT id FROM faces WHERE person_id=?", (self.cur,)):
            people.mark_unclear(self.db, r["id"])
        self.qi += 1; self.next_group()

    # ---------- part 2 ----------
    def build_check_page(self):
        w = QWidget(); l = QVBoxLayout(w)
        self.step2 = QLabel(); self.step2.setObjectName("chip"); self.step2.setProperty("kind", "pause"); l.addWidget(self.step2, 0, Qt.AlignLeft)
        self.q2 = QLabel(); self.q2.setObjectName("h1"); l.addWidget(self.q2)
        self.face_big = QLabel(); self.face_big.setFixedSize(320, 320); self.face_big.setAlignment(Qt.AlignCenter); self.face_big.setStyleSheet("background:#e9f3f2; border-radius:16px;")
        self.ref_row = QHBoxLayout(); self.refs = []
        for _ in range(4):
            r = QLabel(); r.setFixedSize(92, 92); r.setStyleSheet("background:#e9f3f2; border-radius:46px;"); self.refs.append(r); self.ref_row.addWidget(r)
        self.ref_row.addStretch()
        top = QHBoxLayout(); top.addWidget(self.face_big)
        side = QVBoxLayout(); lab = QLabel("Known photos of this person:"); lab.setObjectName("muted"); side.addWidget(lab); side.addLayout(self.ref_row); side.addStretch(); top.addLayout(side, 1)
        l.addLayout(top)
        row = QHBoxLayout()
        yes = QPushButton("Yes (Y)"); yes.setObjectName("bigbtn"); yes.clicked.connect(lambda: self.answer("yes"))
        no = QPushButton("No (N)"); no.setObjectName("danger"); no.clicked.connect(lambda: self.answer("no"))
        un = QPushButton("Not sure (S)"); un.clicked.connect(lambda: self.answer("unsure"))
        fin = QPushButton("Finish later"); fin.clicked.connect(self.finish)
        for b in (yes, no, un): row.addWidget(b)
        row.addStretch(); row.addWidget(fin); l.addLayout(row); l.addStretch()
        return w

    # ---------- part 1b: "are these the same person?" ----------
    def build_merge_page(self):
        w = QWidget(); l = QVBoxLayout(w)
        self.step3 = QLabel(); self.step3.setObjectName("chip"); self.step3.setProperty("kind", "work"); l.addWidget(self.step3, 0, Qt.AlignLeft)
        t = QLabel("Are these the same person?"); t.setObjectName("h1"); l.addWidget(t)
        self.msub = QLabel("The app found two groups that look alike."); self.msub.setObjectName("muted"); l.addWidget(self.msub)
        row = QHBoxLayout(); self.mside = []
        for _ in range(2):
            card = QFrame(); card.setObjectName("statuscard"); cl = QVBoxLayout(card)
            title = QLabel(); title.setObjectName("settingtitle"); cl.addWidget(title)
            g = QGridLayout(); labs = []
            for i in range(4):
                lab = QLabel(); lab.setFixedSize(130, 130); lab.setAlignment(Qt.AlignCenter); lab.setStyleSheet("background:#e9f3f2; border-radius:12px;")
                g.addWidget(lab, i // 2, i % 2); labs.append(lab)
            cl.addLayout(g); row.addWidget(card); self.mside.append((title, labs))
        l.addLayout(row)
        b = QHBoxLayout()
        yes = QPushButton("Yes, same person (Y)"); yes.setObjectName("bigbtn"); yes.clicked.connect(lambda: self.answer_merge("yes"))
        no = QPushButton("No, different (N)"); no.setObjectName("danger"); no.clicked.connect(lambda: self.answer_merge("no"))
        un = QPushButton("Not sure (S)"); un.clicked.connect(lambda: self.answer_merge("unsure"))
        fin = QPushButton("Finish later"); fin.clicked.connect(self.finish)
        for x in (yes, no, un): b.addWidget(x)
        b.addStretch(); b.addWidget(fin); l.addLayout(b); l.addStretch()
        return w

    def start_merges(self):
        self.pairs = people.merge_suggestions(self.db); self.mi = 0
        self.show_merge()

    def show_merge(self):
        while self.mi < len(self.pairs):
            a, b, _ = self.pairs[self.mi]
            if self.db.one("SELECT 1 FROM people WHERE id=?", (a,)) and self.db.one("SELECT 1 FROM people WHERE id=?", (b,)):
                break
            self.mi += 1
        if self.mi >= len(self.pairs):
            return self.start_checks(skip_merge=True)
        a, b, sim = self.pairs[self.mi]; self.cur_pair = (a, b)
        self.step3.setText(f"Suggestion {self.mi + 1} of {len(self.pairs)}")
        for (title, labs), pid in zip(self.mside, (a, b)):
            nm = self.db.one("SELECT name FROM people WHERE id=?", (pid,))["name"]
            title.setText(nm or "Not named yet")
            faces = [r["id"] for r in self.db.all("SELECT id FROM faces WHERE person_id=? AND state!='unclear' ORDER BY quality DESC LIMIT 4", (pid,))]
            for i, lab in enumerate(labs):
                if i < len(faces):
                    lab.setPixmap(_pm(self.db, faces[i], 130)); lab.show()
                else:
                    lab.clear(); lab.hide()
        self.stack.setCurrentIndex(3)

    def answer_merge(self, what):
        if self.stack.currentIndex() != 3:
            return
        a, b = self.cur_pair
        if what == "yes":
            na = self.db.one("SELECT name FROM people WHERE id=?", (a,))["name"]
            if na:  # keep the named one
                people.merge(self.db, b, a)
            else:
                people.merge(self.db, a, b)
            self.stats["merged"] += 1
        elif what == "no":
            people.say_not_same(self.db, a, b)
        self.mi += 1; self.show_merge()

    def start_checks(self, skip_merge=False):
        if not skip_merge and people.merge_suggestions(self.db):
            return self.start_merges()
        self.checks = self.uncertain_faces(); self.ci = 0
        if not self.checks:
            return self.finish()
        self.show_check()

    def show_check(self):
        while self.ci < len(self.checks) and not self.db.one("SELECT 1 FROM faces WHERE id=? AND state='uncertain'", (self.checks[self.ci],)):
            self.ci += 1
        if self.ci >= len(self.checks):
            return self.finish()
        fid = self.checks[self.ci]
        r = self.db.one("SELECT f.person_id, pe.name FROM faces f JOIN people pe ON pe.id=f.person_id WHERE f.id=?", (fid,))
        self.cur_face, self.cur_person = fid, r["person_id"]
        self.step2.setText(f"Question {self.ci + 1} of {len(self.checks)}")
        self.q2.setText(f"Is this {r['name']}?")
        self.face_big.setPixmap(_pm(self.db, fid, 320))
        refs = [x["id"] for x in self.db.all("SELECT id FROM faces WHERE person_id=? AND state='confirmed' ORDER BY quality DESC LIMIT 4", (r["person_id"],))]
        for i, lab in enumerate(self.refs):
            if i < len(refs):
                lab.setPixmap(round_pixmap(_pm(self.db, refs[i], 92), 46).scaled(92, 92, Qt.KeepAspectRatio, Qt.SmoothTransformation)); lab.show()
            else:
                lab.clear(); lab.hide()
        self.stack.setCurrentIndex(1)

    def answer(self, what):
        if self.stack.currentIndex() == 3:
            return self.answer_merge(what)
        if self.stack.currentIndex() != 1:
            return
        if what == "yes":
            people.confirm(self.db, self.cur_face); self.stats["yes"] += 1
        elif what == "no":
            people.reject(self.db, self.cur_face); self.stats["no"] += 1
        else:
            people.mark_unclear(self.db, self.cur_face)
        self.ci += 1; self.show_check()

    # ---------- end ----------
    def build_done_page(self):
        w = QWidget(); l = QVBoxLayout(w)
        l.addStretch()
        self.done_t = QLabel(); self.done_t.setObjectName("h1"); self.done_t.setAlignment(Qt.AlignCenter); l.addWidget(self.done_t)
        self.done_s = QLabel(); self.done_s.setWordWrap(True); self.done_s.setAlignment(Qt.AlignCenter); self.done_s.setObjectName("muted"); l.addWidget(self.done_s)
        b = QPushButton("Done"); b.setObjectName("bigbtn"); b.clicked.connect(self.accept); l.addWidget(b, 0, Qt.AlignCenter)
        l.addStretch()
        return w

    def finish(self):
        s = self.stats
        left_unnamed = len(self.unnamed_groups()); left_q = len(self.uncertain_faces())
        self.done_t.setText("All done!" if not (left_unnamed or left_q) else "Saved. You can continue any time.")
        self.done_s.setText(f"Named {s['named']} people, joined {s['merged']} groups, answered {s['yes'] + s['no']} questions."
                            + (f"\n{left_unnamed} groups still have no name." if left_unnamed else "") + (f"\n{left_q} questions are still open." if left_q else ""))
        self.stack.setCurrentIndex(2)

    def done(self, r):
        self.win.refresh_all()
        super().done(r)
