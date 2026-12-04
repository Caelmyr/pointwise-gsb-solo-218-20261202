"""Durable takes, frame witnesses, immutable screenings and paper edits."""

from contextlib import closing
from hashlib import sha256
import json
from uuid import uuid4

from .demo import TRAINING_LABEL, TRAINING_SOURCE, training_frames
from .film_time import Rate
from .store import MissingRecord, StaleRecord, json_text
from .values import InputError, integer, mapping, now_iso, record_id, text_value


SCHEMA = """
CREATE TABLE IF NOT EXISTS film_take (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  slate TEXT NOT NULL, title TEXT NOT NULL, camera TEXT NOT NULL,
  rate TEXT NOT NULL, source_start INTEGER NOT NULL,
  synthetic INTEGER NOT NULL, created_at TEXT NOT NULL,
  UNIQUE(workspace_id, slate)
);
CREATE TABLE IF NOT EXISTS film_frame (
  capture_id TEXT PRIMARY KEY REFERENCES capture(id),
  take_id TEXT NOT NULL REFERENCES film_take(id),
  ordinal INTEGER NOT NULL, UNIQUE(take_id,ordinal)
);
CREATE TABLE IF NOT EXISTS film_witness (
  id TEXT PRIMARY KEY,
  capture_id TEXT NOT NULL REFERENCES film_frame(capture_id),
  body TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS film_screening (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  title TEXT NOT NULL, operation TEXT NOT NULL,
  basis TEXT NOT NULL, result TEXT NOT NULL,
  fingerprint TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS film_edit (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  title TEXT NOT NULL, rate TEXT NOT NULL,
  timeline TEXT NOT NULL, fingerprint TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS film_handover (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  edit_id TEXT NOT NULL,
  title TEXT NOT NULL,
  contract TEXT NOT NULL,
  audit TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS film_handover_review (
  id TEXT PRIMARY KEY,
  handover_id TEXT NOT NULL REFERENCES film_handover(id),
  verdict TEXT NOT NULL,
  ordinary TEXT NOT NULL,
  report TEXT NOT NULL,
  package_name TEXT NOT NULL,
  package_fingerprint TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS film_takes_workspace ON film_take(workspace_id,slate);
CREATE INDEX IF NOT EXISTS film_witness_frame ON film_witness(capture_id,created_at);
CREATE INDEX IF NOT EXISTS film_screening_workspace ON film_screening(workspace_id,created_at);
CREATE INDEX IF NOT EXISTS film_edit_workspace ON film_edit(workspace_id,created_at);
CREATE INDEX IF NOT EXISTS film_handover_workspace ON film_handover(workspace_id,created_at);
CREATE INDEX IF NOT EXISTS film_handover_review_handover ON film_handover_review(handover_id,created_at);
"""
MAX_TAKES = 18
MAX_TAKE_FRAMES = 24
MAX_FILM_FRAMES = 96
MAX_WITNESSES_PER_FRAME = 24
MAX_SCREENINGS = 80
MAX_EDITS = 40
MAX_HANDOVERS = 20
MAX_HANDOVER_REVIEWS = 60
WITNESS_KINDS = {"actor", "eyeline", "prop", "gesture", "landmark", "effect"}


def _stable_hash(body):
    return sha256(json_text(body).encode("utf-8")).hexdigest()


def _take_value(row):
    result = dict(row)
    result["synthetic"] = bool(row["synthetic"])
    return result


def _witness_value(row):
    result = dict(row)
    body = json.loads(result.pop("body"))
    return result | body


def _file_value(row, columns):
    result = dict(row)
    for name in columns:
        result[name] = json.loads(result[name])
    return result


def _xy(value, shape, label):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise InputError(f"Choose a native x and y for {label}.")
    height, width = shape
    return [integer(value[0], "Original x", 0, width - 1), integer(value[1], "Original y", 0, height - 1)]


def _witness_body(raw, frame):
    item = mapping(raw, "Frame witness")
    kind = item.get("kind")
    if kind not in WITNESS_KINDS:
        raise InputError("Choose an actor, eyeline, prop, gesture, landmark or effect witness.")
    body = {
        "kind": kind,
        "label": text_value(item.get("label"), "Witness name", 60),
        "note": text_value(item.get("note", ""), "Witness note", 240, required=False),
        "point": _xy(item.get("point"), frame.shape, "the mark"),
    }
    if kind == "eyeline":
        body["target"] = _xy(item.get("target"), frame.shape, "the directed look")
        if body["point"] == body["target"]:
            raise InputError("An eyeline needs two different original points.")
    return body


def native_point(frame, point):
    x, y = point
    supported = bool(frame.valid[y, x])
    return {"xy": [x, y], "supported": supported, "rgb": frame.rgb[y, x].tolist() if supported else None}


def witness_evidence(body, frame):
    point = native_point(frame, body["point"])
    evidence = {"point_read": point, "usable": point["supported"]}
    if body.get("target"):
        target = native_point(frame, body["target"])
        evidence.update({"target_read": target, "usable": point["supported"] and target["supported"]})
    return evidence


class FilmStore:
    def __init__(self, workspaces):
        self.workspaces = workspaces
        with closing(workspaces.connect()) as connection:
            connection.executescript(SCHEMA)

    def take_rows(self, workspace_id):
        self.workspaces.find_workspace(workspace_id)
        with closing(self.workspaces.connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM film_take WHERE workspace_id=? ORDER BY slate", (workspace_id,)
            ).fetchall()
        return [_take_value(row) for row in rows]

    def frames(self, take):
        rate = Rate.parse(take["rate"])
        with closing(self.workspaces.connect()) as connection:
            rows = connection.execute(
                "SELECT film_frame.*,capture.width,capture.height,capture.frame_hash,capture.detector_count AS valid_count "
                "FROM film_frame JOIN capture ON capture.id=film_frame.capture_id "
                "WHERE film_frame.take_id=? ORDER BY ordinal", (take["id"],)
            ).fetchall()
        return [dict(row) | {"timecode": rate.timecode(take["source_start"] + row["ordinal"])} for row in rows]

    def find_take(self, take_id, workspace_id=None):
        chosen = record_id(take_id, "take")
        with closing(self.workspaces.connect()) as connection:
            row = connection.execute("SELECT * FROM film_take WHERE id=?", (chosen,)).fetchone()
        if row is None or (workspace_id is not None and row["workspace_id"] != workspace_id):
            raise MissingRecord("This take does not belong to the active project.")
        take = _take_value(row)
        return take | {"frames": self.frames(take)}

    def film_frame(self, frame_id, workspace_id=None):
        capture = self.workspaces.find_capture(frame_id, workspace_id)
        with closing(self.workspaces.connect()) as connection:
            info = connection.execute("SELECT * FROM film_frame WHERE capture_id=?", (capture.id,)).fetchone()
        if info is None:
            raise MissingRecord("This image is not an indexed frame of a take.")
        take = self.find_take(info["take_id"], capture.workspace_id)
        frame = self.workspaces.load_frame(capture)
        return take, int(info["ordinal"]), capture, frame

    def frame_info(self, frame_id, workspace_id=None):
        take, ordinal, capture, frame = self.film_frame(frame_id, workspace_id)
        rate = Rate.parse(take["rate"])
        return {
            "capture_id": capture.id,
            "take_id": take["id"],
            "slate": take["slate"],
            "ordinal": ordinal,
            "timecode": rate.timecode(take["source_start"] + ordinal),
            "source_hash": capture.frame_hash,
            "width": frame.shape[1], "height": frame.shape[0],
            "synthetic": bool(frame.metadata.synthetic),
            "witnesses": self.witnesses(capture.id, frame),
        }

    def _take_fields(self, workspace_id, details, count, synthetic=False):
        rate = Rate.parse(details.get("rate"))
        start = rate.source_index(details.get("start"))
        rate.valid_run(start, count)
        slate = text_value(details.get("slate"), "Take slate", 16)
        title = text_value(details.get("title"), "Take title", 100)
        camera = text_value(details.get("camera", ""), "Camera", 48, required=False)
        return (uuid4().hex, workspace_id, slate, title, camera, rate.name, start, int(synthetic), now_iso())

    @staticmethod
    def _insert_take(connection, fields, capture_ids):
        taken = connection.execute("SELECT count(*) FROM film_take WHERE workspace_id=?", (fields[1],)).fetchone()[0]
        if taken >= MAX_TAKES:
            raise InputError("This scene has reached its take limit.")
        if connection.execute("SELECT 1 FROM film_take WHERE workspace_id=? AND slate=?", (fields[1], fields[2])).fetchone():
            raise InputError("This scene already has a take with that slate.")
        connection.execute("INSERT INTO film_take VALUES(?,?,?,?,?,?,?,?,?)", fields)
        connection.executemany("INSERT INTO film_frame VALUES(?,?,?)", [(key, fields[0], i) for i, key in enumerate(capture_ids)])

    def add_take(self, workspace_id, details, frames):
        key = self.workspaces.find_workspace(workspace_id)["id"]
        if not 1 <= len(frames) <= MAX_TAKE_FRAMES:
            raise InputError(f"A take contains 1 to {MAX_TAKE_FRAMES} original frames.")
        if len({frame.shape for frame in frames}) != 1:
            raise InputError("Keep one native raster size per take.")
        fields = self._take_fields(key, details, len(frames))
        captures = [self.workspaces._capture_fields(key, frame) for frame in frames]
        with self.workspaces.transaction() as connection:
            existing = connection.execute("SELECT count(*) FROM capture WHERE workspace_id=?", (key,)).fetchone()[0]
            if existing + len(captures) > MAX_FILM_FRAMES:
                raise InputError("This scene has reached its original-frame limit.")
            connection.executemany("INSERT INTO capture VALUES(?,?,?,?,?,?,?,?,?)", captures)
            self._insert_take(connection, fields, [capture[0] for capture in captures])
        return self.find_take(fields[0], key)

    def init_demo(self):
        samples = list(training_frames())
        scene = self.workspaces.create_demo(TRAINING_SOURCE, TRAINING_LABEL,
            "Six takes at the signal station. All images are procedural teaching stills.", [item[2] for item in samples])
        existing = self.take_rows(scene["id"])
        if existing:
            return scene
        captures = {item.measurement.name: item.id for item in self.workspaces.list_captures(scene["id"])}
        per_take = {}
        for shot, ordinal, frame, people, radio in samples:
            per_take.setdefault(shot["slug"], []).append((shot, ordinal, frame, people, radio))
        with self.workspaces.transaction() as connection:
            if connection.execute("SELECT 1 FROM film_take WHERE workspace_id=?", (scene["id"],)).fetchone():
                return scene
            for i, sample in enumerate(per_take.values()):
                shot = sample[0][0]
                start = f"01:00:{i * 5:02}:00"
                details = {"slate": shot["slug"], "title": shot["name"], "camera": shot["slug"][0], "rate": "24", "start": start}
                fields = self._take_fields(scene["id"], details, len(sample), synthetic=True)
                keys = [captures[item[2].metadata.name] for item in sample]
                self._insert_take(connection, fields, keys)
                for key, (_, ordinal, _, people, radio) in zip(keys, sample, strict=True):
                    self._seed_witnesses(connection, key, shot["slug"], ordinal, people, radio)
        return scene

    @staticmethod
    def _seed_witnesses(connection, capture_id, slate, ordinal, people, radio):
        items = []
        for actor, data in people.items():
            items.append({"kind": "actor", "label": actor, "point": list(data["mark"]), "note": "Costume witness"})
            items.append({"kind": "eyeline", "label": actor, "point": list(data["eye"]), "target": list(data["look"]), "note": "Native head direction"})
            items.append({"kind": "gesture", "label": f"{actor} hand", "point": list(data["hand"]), "note": "Radio reach" if ordinal > 1 else "At rest"})
        items.append({"kind": "effect", "label": "Radio lamp", "point": list(radio), "note": "On" if ordinal >= 3 else "Off"})
        if slate == "B01" and 1 <= ordinal <= 3:
            items.append({"kind": "effect", "label": "Reply lamp", "point": [428, 188], "note": "Live reply"})
        stamp = now_iso()
        connection.executemany("INSERT INTO film_witness VALUES(?,?,?,1,?,?)", [
            (uuid4().hex, capture_id, json_text(body), stamp, stamp) for body in items
        ])

    def witnesses(self, capture_id, frame=None):
        if frame is None:
            _, _, _, frame = self.film_frame(capture_id)
        with closing(self.workspaces.connect()) as connection:
            records = connection.execute("SELECT * FROM film_witness WHERE capture_id=? ORDER BY created_at,id", (capture_id,)).fetchall()
        items = [_witness_value(row) for row in records]
        return [item | witness_evidence(item, frame) for item in items]

    def create_witness(self, workspace_id, capture_id, data):
        _, _, capture, frame = self.film_frame(capture_id, workspace_id)
        body = _witness_body(data, frame)
        stamp = now_iso()
        key = uuid4().hex
        with self.workspaces.transaction() as connection:
            count = connection.execute("SELECT count(*) FROM film_witness WHERE capture_id=?", (capture.id,)).fetchone()[0]
            if count >= MAX_WITNESSES_PER_FRAME:
                raise InputError("This frame has reached its witness limit.")
            connection.execute("INSERT INTO film_witness VALUES(?,?,?,1,?,?)", (key, capture.id, json_text(body), stamp, stamp))
        return {"id": key, "version": 1} | body | witness_evidence(body, frame)

    def update_witness(self, workspace_id, capture_id, witness_id, data):
        _, _, capture, frame = self.film_frame(capture_id, workspace_id)
        key = record_id(witness_id, "witness")
        version = integer(data.get("version"), "Witness version", 1, 100000)
        body = _witness_body(data, frame)
        with self.workspaces.transaction() as connection:
            old = connection.execute("SELECT version FROM film_witness WHERE id=? AND capture_id=?", (key, capture.id)).fetchone()
            if old is None:
                raise MissingRecord("This frame witness no longer exists.")
            if old["version"] != version:
                raise StaleRecord("This witness changed. Reload the frame before editing it.")
            connection.execute("UPDATE film_witness SET body=?, version=version+1, updated_at=? WHERE id=?", (json_text(body), now_iso(), key))
        return {"id": key, "version": version + 1} | body | witness_evidence(body, frame)

    def save_screening(self, workspace_id, title, operation, basis, result):
        name = text_value(title, "Screening title", 100)
        record = {"operation": operation, "basis": basis, "result": result}
        key = uuid4().hex
        fingerprint = _stable_hash(record)
        stamp = now_iso()
        with self.workspaces.transaction() as connection:
            count = connection.execute("SELECT count(*) FROM film_screening WHERE workspace_id=?", (workspace_id,)).fetchone()[0]
            if count >= MAX_SCREENINGS:
                raise InputError("This scene has reached its saved-screening limit.")
            connection.execute("INSERT INTO film_screening VALUES(?,?,?,?,?,?,?,?)",
                (key, workspace_id, name, operation, json_text(basis), json_text(result), fingerprint, stamp))
        return {"id": key, "title": name, "created_at": stamp, "fingerprint": fingerprint} | record

    def screening(self, workspace_id, record_id_raw):
        key = record_id(record_id_raw, "screening")
        with closing(self.workspaces.connect()) as connection:
            row = connection.execute("SELECT * FROM film_screening WHERE workspace_id=? AND id=?", (workspace_id, key)).fetchone()
        if row is None:
            raise MissingRecord("This saved screening does not belong to the active scene.")
        result = _file_value(row, ("basis", "result"))
        linked = {name: result[name] for name in ("basis", "operation", "result")}
        if result["fingerprint"] != _stable_hash(linked):
            raise StaleRecord("This screening's stored evidence fingerprint no longer agrees.")
        return result

    def save_edit(self, workspace_id, title, rate, timeline):
        name = text_value(title, "Edit title", 100)
        key = uuid4().hex
        fingerprint = _stable_hash({"rate": rate, "timeline": timeline})
        stamp = now_iso()
        with self.workspaces.transaction() as connection:
            count = connection.execute("SELECT count(*) FROM film_edit WHERE workspace_id=?", (workspace_id,)).fetchone()[0]
            if count >= MAX_EDITS:
                raise InputError("This scene has reached its saved-edit limit.")
            connection.execute("INSERT INTO film_edit VALUES(?,?,?,?,?,?,?)", (key, workspace_id, name, rate, json_text(timeline), fingerprint, stamp))
        return {"id": key, "title": name, "rate": rate, "timeline": timeline, "fingerprint": fingerprint, "created_at": stamp}

    def edit(self, workspace_id, edit_id):
        key = record_id(edit_id, "edit")
        with closing(self.workspaces.connect()) as connection:
            row = connection.execute("SELECT * FROM film_edit WHERE workspace_id=? AND id=?", (workspace_id, key)).fetchone()
        if row is None:
            raise MissingRecord("This edit does not belong to the active scene.")
        result = _file_value(row, ("timeline",))
        if result["fingerprint"] != _stable_hash({name: result[name] for name in ("rate", "timeline")}):
            raise StaleRecord("The saved edit's fingerprint no longer agrees.")
        return result

    def records(self, workspace_id):
        with closing(self.workspaces.connect()) as connection:
            screenings = connection.execute(
                "SELECT id,title,operation,fingerprint,created_at FROM film_screening WHERE workspace_id=? ORDER BY created_at DESC,id",
                (workspace_id,)).fetchall()
            edits = connection.execute(
                "SELECT id,title,rate,fingerprint,created_at FROM film_edit WHERE workspace_id=? ORDER BY created_at DESC,id",
                (workspace_id,)).fetchall()
            handovers = connection.execute(
                "SELECT h.id,h.edit_id,h.title,h.fingerprint,h.created_at,"
                " (SELECT r.verdict FROM film_handover_review r WHERE r.handover_id=h.id ORDER BY r.created_at DESC,r.id LIMIT 1) AS latest_verdict,"
                " (SELECT count(*) FROM film_handover_review r WHERE r.handover_id=h.id) AS review_count "
                "FROM film_handover h WHERE h.workspace_id=? ORDER BY h.created_at DESC,h.id",
                (workspace_id,)).fetchall()
        return {"screenings": [dict(item) for item in screenings], "edits": [dict(item) for item in edits],
                "handovers": [dict(item) for item in handovers]}

    def save_handover(self, workspace_id, edit_id, title, contract, audit):
        key = self.workspaces.find_workspace(workspace_id)["id"]
        name = text_value(title, "Handover title", 120)
        handover_key = uuid4().hex
        stamp = now_iso()
        fingerprint = _stable_hash({"format": "cutledger.handover.v1", "contract": contract, "audit": audit})
        with self.workspaces.transaction() as connection:
            count = connection.execute("SELECT count(*) FROM film_handover WHERE workspace_id=?", (key,)).fetchone()[0]
            if count >= MAX_HANDOVERS:
                raise InputError("This scene has reached its handover limit.")
            connection.execute(
                "INSERT INTO film_handover VALUES(?,?,?,?,?,?,?,?)",
                (handover_key, key, edit_id, name, json_text(contract), json_text(audit), fingerprint, stamp))
        return self.handover(key, handover_key)

    def handover(self, workspace_id, handover_id):
        key = record_id(handover_id, "handover")
        self.workspaces.find_workspace(workspace_id)
        with closing(self.workspaces.connect()) as connection:
            row = connection.execute(
                "SELECT * FROM film_handover WHERE id=? AND workspace_id=?", (key, workspace_id)).fetchone()
            if row is None:
                raise MissingRecord("This continuity handover does not belong to the active scene.")
            reviews = connection.execute(
                "SELECT * FROM film_handover_review WHERE handover_id=? ORDER BY created_at DESC,id", (key,)).fetchall()
        result = dict(row)
        result["contract"] = json.loads(result.pop("contract"))
        result["audit"] = json.loads(result.pop("audit"))
        result["reviews"] = [self._review_value(row) for row in reviews]
        return result

    @staticmethod
    def _review_value(row):
        result = dict(row)
        result["ordinary"] = json.loads(result.pop("ordinary"))
        report = json.loads(result.pop("report"))
        result["report"] = report
        return result

    def save_handover_review(self, handover_id, verdict, ordinary, report, package_name, package_fingerprint):
        key = record_id(handover_id, "handover")
        review_key = uuid4().hex
        stamp = now_iso()
        name = text_value(package_name or "returned-package.zip", "Package name", 200)
        with self.workspaces.transaction() as connection:
            exists = connection.execute("SELECT 1 FROM film_handover WHERE id=?", (key,)).fetchone()
            if exists is None:
                raise MissingRecord("This continuity handover no longer exists.")
            count = connection.execute("SELECT count(*) FROM film_handover_review WHERE handover_id=?", (key,)).fetchone()[0]
            if count >= MAX_HANDOVER_REVIEWS:
                raise InputError("This handover has reached its re-verification limit.")
            connection.execute(
                "INSERT INTO film_handover_review VALUES(?,?,?,?,?,?,?,?)",
                (review_key, key, verdict, json_text(ordinary), json_text(report), name,
                 package_fingerprint, stamp))
        return {
            "id": review_key, "handover_id": key, "verdict": verdict, "ordinary": ordinary,
            "report": report, "package_name": name, "package_fingerprint": package_fingerprint,
            "created_at": stamp}
