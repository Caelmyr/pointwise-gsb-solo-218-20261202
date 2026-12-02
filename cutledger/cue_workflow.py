"""Subtitle handoff workflow on top of a locked paper edit."""

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from . import cue
from . import paper_edit
from .cue_demo import (
    CUE_FRAME_COUNT, CUE_LABEL, CUE_RATE, CUE_SOURCE,
    ELI_LABEL_RGB, ELI_LABEL_XY, ELI_NUMBER_RGB, ELI_NUMBER_XY, ELI_STATE_XY,
    LOWERED_RGB, MIR_LABEL_RGB, MIR_LABEL_XY, MIR_NUMBER_RGB, MIR_NUMBER_XY, MIR_STATE_XY,
    RAISED_RGB, cue_frames,
)
from .film_time import Rate
from .values import InputError, integer, now_iso


CUE_SLATE = "C01"
CUE_EDIT_TITLE = "Locked cue-card cut"
CUE_LOCK_TITLE = "Cue-card subtitle handoff"
EXERCISE_MINIMUM = 4


def exercise_sheet():
    """The clapper's field sheet for the supplied ten-frame exercise."""
    return {
        "raised_rgb": list(RAISED_RGB), "lowered_rgb": list(LOWERED_RGB),
        "performers": [
            {"actor": "Mira", "label_xy": list(MIR_LABEL_XY), "label_rgb": list(MIR_LABEL_RGB),
             "number_xy": list(MIR_NUMBER_XY), "number_rgb": list(MIR_NUMBER_RGB),
             "state_xy": list(MIR_STATE_XY)},
            {"actor": "Eli", "label_xy": list(ELI_LABEL_XY), "label_rgb": list(ELI_LABEL_RGB),
             "number_xy": list(ELI_NUMBER_XY), "number_rgb": list(ELI_NUMBER_RGB),
             "state_xy": list(ELI_STATE_XY)},
        ],
        "events": [
            {"actor": "Mira", "board_number": "17", "board_word": "HOLD",
             "first_frame": 1, "last_frame": 8},
            {"actor": "Eli", "board_number": "29", "board_word": "HOLD",
             "first_frame": 1, "last_frame": 8},
        ],
    }


def init_cue_exercise(film, workspaces):
    """Create the locked 25 fps ten-frame exercise scene, take and paper edit."""
    existing = workspaces.workspaces()
    for scene in existing:
        if scene.get("source") == CUE_SOURCE:
            scene_id = scene["id"]
            break
    else:
        demo = workspaces.create_demo(CUE_SOURCE, CUE_LABEL,
                                      "Silent rehearsal cue-card lock. Procedural teaching stills.",
                                      (frame for _, frame in cue_frames()))
        scene_id = demo["id"]
    takes = film.take_rows(scene_id)
    if not takes:
        details = {"slate": CUE_SLATE, "title": "Cue-card two-shot", "camera": "C",
                   "rate": CUE_RATE, "start": "01:00:00:00"}
        take = film.add_take(scene_id, details, [frame for _, frame in cue_frames()])
    else:
        take = film.find_take(takes[0]["id"], scene_id)
    if not film.records(scene_id)["edits"]:
        timeline = paper_edit.timeline(
            film, scene_id, CUE_RATE,
            [{"take_id": take["id"], "first": 0, "last": CUE_FRAME_COUNT - 1}])
        film.save_edit(scene_id, CUE_EDIT_TITLE, CUE_RATE, timeline)
    scene = film.records(scene_id)
    # Only the clapper field sheet is handed to the client; the raise verdict
    # is derived by reading the stored pixels, never from a hidden answer key.
    return {"scene_id": scene_id, "take_id": take["id"],
            "edit_id": scene["edits"][0]["id"], "frame_count": CUE_FRAME_COUNT,
            "minimum_frames": EXERCISE_MINIMUM, "field_sheet": exercise_sheet()}


def _cut_accessor(film, workspaces, scene_id, edit):
    """Map each printed cut frame to the stored original and source bytes."""
    ordered = []
    for clip in edit["timeline"]:
        for capture_id in clip["capture_ids"]:
            capture = workspaces.find_capture(capture_id, scene_id)
            ordered.append((capture_id, capture))
    cache = {}

    def load(cut_index):
        if cut_index < 0 or cut_index >= len(ordered):
            raise InputError(f"Cut frame {cut_index} is outside the locked cut.")
        capture_id, capture = ordered[cut_index]
        if capture_id not in cache:
            cache[capture_id] = workspaces.load_frame(capture)
        return cache[capture_id]

    return load, ordered


def analyse(film, cue_store, workspaces, scene_id, edit_id, payload):
    edit = film.edit(scene_id, edit_id)
    rate = Rate.parse(edit["rate"])
    load_frame, ordered = _cut_accessor(film, workspaces, scene_id, edit)
    frame_count = len(ordered)
    first_frame = load_frame(0)
    minimum = integer(payload.get("minimum_frames", EXERCISE_MINIMUM), "Minimum reading frames", 1, frame_count)
    performers, events = cue.parse_sheet(payload, first_frame.shape, frame_count)
    evidence = cue.evaluate_events(load_frame, frame_count, performers, events)
    single, joint = cue.build_schedules(evidence, frame_count, minimum)
    return {"edit_id": edit_id, "rate": rate.name, "frame_count": frame_count,
            "minimum_frames": minimum, "field_sheet": payload, "evidence": evidence,
            "schedules": {"single": single, "joint": joint}}


def adopt(film, cue_store, workspaces, scene_id, edit_id, payload):
    analysis = analyse(film, cue_store, workspaces, scene_id, edit_id, payload)
    mode_name = payload.get("mode") if isinstance(payload, dict) else None
    if mode_name not in (cue.SINGLE, cue.JOINT):
        raise InputError("Choose the single or joint schedule to adopt.")
    report = analysis["schedules"][mode_name]
    blocks = cue.adopt_schedule(report, analysis["evidence"], analysis["frame_count"], analysis["minimum_frames"])
    rate = Rate.parse(analysis["rate"])
    vtt_text = cue.render_vtt(blocks, rate)
    basis = cue.evidence_basis(blocks)
    stamp = now_iso()
    title = payload.get("title") or CUE_LOCK_TITLE
    lock_id, fingerprint = cue_store.save(
        scene_id, edit_id, title, rate.name, analysis["minimum_frames"], analysis["field_sheet"],
        analysis["evidence"], analysis["schedules"], {"mode": mode_name}, blocks, basis, vtt_text, stamp)
    return {"id": lock_id, "title": title, "edit_id": edit_id, "rate": rate.name,
            "adopted_mode": mode_name, "blocks": blocks, "basis": basis, "vtt": vtt_text,
            "schedules": analysis["schedules"], "evidence": analysis["evidence"],
            "dropped": analysis["schedules"][cue.JOINT if mode_name == cue.SINGLE else cue.SINGLE],
            "fingerprint": fingerprint, "created_at": stamp}


def _read_delivery(zip_bytes):
    if not zip_bytes:
        raise InputError("Choose the returned lock ZIP.")
    try:
        with ZipFile(BytesIO(zip_bytes)) as root:
            names = set(root.namelist())
            if cue.VTT_NAME not in names:
                raise InputError(f"The returned ZIP must contain {cue.VTT_NAME}.")
            vtt_text = root.read(cue.VTT_NAME).decode("utf-8")
            # Repack every non-subtitle member unchanged so the existing
            # picture-package gate sees the editor's exact lock files.
            picture = BytesIO()
            with ZipFile(picture, "w") as repack:
                for info in root.infolist():
                    if info.filename != cue.VTT_NAME:
                        repack.writestr(info, root.read(info.filename))
            return vtt_text, picture.getvalue(), names
    except BadZipFile as exc:
        raise InputError("The returned lock file is not a readable ZIP.") from exc
    except UnicodeDecodeError as exc:
        raise InputError("The returned WebVTT must be UTF-8 text.") from exc


def verify_delivery(film, cue_store, workspaces, scene_id, edit_id, zip_bytes, window=None):
    """Check the returned lock ZIP and its real VTT against the locked frames."""
    edit = film.edit(scene_id, edit_id)
    rate = Rate.parse(edit["rate"])
    load_frame, ordered = _cut_accessor(film, workspaces, scene_id, edit)
    frame_count = len(ordered)
    vtt_text, picture_bytes, names = _read_delivery(zip_bytes)
    # Re-verify the picture package through the existing gate before trusting it.
    picture_report = paper_edit.inspect_package(picture_bytes) if "edit.edl" in names else None
    locks = cue_store.locks(scene_id)
    active = next((row for row in locks if row["edit_id"] == edit_id), None)
    if active is None:
        raise InputError("Save a subtitle lock for this cut before verifying a delivery.")
    saved = cue_store.open(scene_id, active["id"])
    performers, events = cue.parse_sheet(saved["field_sheet"], load_frame(0).shape, frame_count)
    evidence = cue.evaluate_events(load_frame, frame_count, performers, events)
    minimum = saved["minimum_frames"]
    permission = window or (0, frame_count - 1)
    report = cue.verify_returned_vtt(vtt_text, evidence, rate, frame_count, minimum, permission)
    return {"picture": picture_report, "vtt_file": cue.VTT_NAME, "permission_window": list(permission),
            "minimum_frames": minimum, "lock_fingerprint": saved["fingerprint"], **report}
