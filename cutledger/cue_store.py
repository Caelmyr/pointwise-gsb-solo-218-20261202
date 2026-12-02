"""Durable subtitle cue locks bound to a saved paper edit and its cut frames."""

from contextlib import closing
import json
from uuid import uuid4

from . import cue
from .film_store import _stable_hash
from .store import MissingRecord, json_text
from .values import InputError, mapping, text_value


SCHEMA = """
CREATE TABLE IF NOT EXISTS film_cue_lock (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  edit_id TEXT NOT NULL REFERENCES film_edit(id),
  title TEXT NOT NULL,
  rate TEXT NOT NULL,
  minimum_frames INTEGER NOT NULL,
  adopted_mode TEXT NOT NULL,
  field_sheet TEXT NOT NULL,
  evidence TEXT NOT NULL,
  schedules TEXT NOT NULL,
  blocks TEXT NOT NULL,
  basis TEXT NOT NULL,
  vtt TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS film_cue_lock_workspace ON film_cue_lock(workspace_id,created_at);
"""
MAX_CUE_LOCKS = 20


class CueStore:
    def __init__(self, workspaces):
        self.workspaces = workspaces
        with closing(workspaces.connect()) as connection:
            connection.executescript(SCHEMA)

    def locks(self, workspace_id):
        self.workspaces.find_workspace(workspace_id)
        with closing(self.workspaces.connect()) as connection:
            rows = connection.execute(
                "SELECT id,title,edit_id,rate,minimum_frames,adopted_mode,fingerprint,created_at "
                "FROM film_cue_lock WHERE workspace_id=? ORDER BY created_at DESC,id", (workspace_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def save(self, workspace_id, edit_id, title, rate_name, minimum_frames, field_sheet,
             evidence, schedules, adopted_mode, blocks, basis, vtt_text, stamp):
        name = text_value(title, "Cue lock title", 100)
        mode = mapping(adopted_mode if isinstance(adopted_mode, dict) else {}, "Adopted schedule")
        chosen = text_value(mode.get("mode"), "Adopted schedule mode", 12)
        if chosen not in (cue.SINGLE, cue.JOINT):
            raise InputError("Choose the single-signature or joint-signature schedule.")
        key = uuid4().hex
        record = {
            "schema": cue.CUE_SCHEMA, "rate": rate_name, "minimum_frames": minimum_frames,
            "field_sheet": field_sheet, "evidence": evidence, "schedules": schedules,
            "adopted_mode": chosen, "blocks": blocks, "basis": basis,
        }
        fingerprint = _stable_hash(record)
        with self.workspaces.transaction() as connection:
            count = connection.execute("SELECT count(*) FROM film_cue_lock WHERE workspace_id=?", (workspace_id,)).fetchone()[0]
            if count >= MAX_CUE_LOCKS:
                raise InputError("This scene has reached its cue-lock limit.")
            connection.execute(
                "INSERT INTO film_cue_lock VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, workspace_id, edit_id, name, rate_name, int(minimum_frames), chosen,
                 json_text(field_sheet), json_text(evidence), json_text(schedules), json_text(blocks),
                 json_text(basis), vtt_text, fingerprint, stamp),
            )
        return key, fingerprint

    def open(self, workspace_id, lock_id):
        from .values import record_id
        key = record_id(lock_id, "cue lock")
        with closing(self.workspaces.connect()) as connection:
            row = connection.execute("SELECT * FROM film_cue_lock WHERE workspace_id=? AND id=?",
                                     (workspace_id, key)).fetchone()
        if row is None:
            raise MissingRecord("This subtitle lock does not belong to the active scene.")
        result = dict(row)
        for name in ("field_sheet", "evidence", "schedules", "blocks", "basis"):
            result[name] = json.loads(result[name])
        stored_fingerprint = result["fingerprint"]
        record = {"schema": cue.CUE_SCHEMA, "rate": result["rate"],
                  "minimum_frames": result["minimum_frames"], "field_sheet": result["field_sheet"],
                  "evidence": result["evidence"], "schedules": result["schedules"],
                  "adopted_mode": result["adopted_mode"], "blocks": result["blocks"], "basis": result["basis"]}
        if stored_fingerprint != _stable_hash(record):
            raise InputError("The saved cue lock no longer matches its evidence fingerprint.")
        return result
