"""Normal continuity, source-frame screening and paper edit routes."""

from datetime import datetime, timedelta, timezone
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file

from . import film_analysis, handover, paper_edit
from .film_time import RATE_NAMES, Rate
from .film_store import FilmStore
from .frame import from_upload
from .values import InputError, mapping, text_value


def _body():
    return mapping(request.get_json(silent=True) or {}, "Request")


def _download(raw, kind, name):
    return send_file(BytesIO(raw), mimetype=kind, as_attachment=True, download_name=name)


def _uploaded_frames():
    details = {name: request.form.get(name, "") for name in ("title", "slate", "camera", "start", "rate")}
    images = request.files.getlist("photos")
    supports = request.files.getlist("supports")
    if not images or not all(entry.filename for entry in images):
        raise InputError("Choose ordered original images for the take.")
    if supports and (len(supports) != len(images) or not all(entry.filename for entry in supports)):
        raise InputError("Attach no masks or one support mask for each original image in the same order.")
    if len(images) > 24:
        raise InputError("A take can contain at most 24 original frames.")
    origin = datetime.now(timezone.utc).replace(microsecond=0)
    frames = []
    frame_pixels = 0
    for ordinal, photo in enumerate(images):
        spec = {"name": f'{details["slate"]} / frame {ordinal + 1:02d}', "captured_at": (origin + timedelta(seconds=ordinal)).isoformat(),
                "instrument": details["camera"], "orientation": "upright", "light_mode": "unrecorded",
                "specimen_kind": "film-frame", "specimen_part": "frame", "take_code": details["slate"],
                "notes": "Original supplied as an ordered frame of a slate."}
        frame = from_upload(photo.stream, spec, supports[ordinal].stream if supports else None)
        frame_pixels += frame.valid.size
        if frame_pixels > 12_000_000:
            raise InputError("The take exceeds 12 million decoded source pixels.")
        frames.append(frame)
    return details, frames


def register(app, workspaces):
    bp = Blueprint("film", __name__, url_prefix="/api/film")
    film = FilmStore(workspaces)
    app.extensions["cutledger"] = film

    @bp.get("/settings")
    def settings():
        return jsonify(rates=RATE_NAMES, screenings=film_analysis.tool_list())

    @bp.post("/demo")
    def open_demo():
        return jsonify(film.init_demo())

    @bp.get("/scenes")
    def scenes():
        return jsonify(scenes=workspaces.workspaces())

    @bp.post("/scenes")
    def create_scene():
        data = _body()
        return jsonify(workspaces.create_workspace(data.get("title"), data.get("description", ""))), 201

    @bp.get("/scenes/<scene>")
    def read_scene(scene):
        project = workspaces.find_workspace(scene)
        takes = [take | {"frames": film.frames(take)} for take in film.take_rows(scene)]
        return jsonify(scene=project, takes=takes, **film.records(scene))

    @bp.post("/scenes/<scene>/takes")
    def intake_take(scene):
        details, frames = _uploaded_frames()
        return jsonify(film.add_take(scene, details, frames)), 201

    @bp.get("/scenes/<scene>/takes/<take>")
    def take_detail(scene, take):
        return jsonify(film.find_take(take, scene))

    @bp.get("/scenes/<scene>/frames/<frame>")
    def frame_detail(scene, frame):
        return jsonify(film.frame_info(frame, scene))

    @bp.post("/scenes/<scene>/frames/<frame>/witnesses")
    def add_witness(scene, frame):
        return jsonify(film.create_witness(scene, frame, _body())), 201

    @bp.put("/scenes/<scene>/frames/<frame>/witnesses/<witness>")
    def edit_witness(scene, frame, witness):
        return jsonify(film.update_witness(scene, frame, witness, _body()))

    @bp.post("/scenes/<scene>/screen")
    def screen(scene):
        data = _body()
        operation = text_value(data.get("operation"), "Screening operation", 40)
        basis, result = film_analysis.execute(film, scene, operation, data.get("frames"), data.get("options", {}))
        if data.get("save") is True:
            return jsonify(film.save_screening(scene, data.get("title"), operation, basis, result)), 201
        return jsonify(operation=operation, basis=basis, result=result)

    @bp.get("/scenes/<scene>/screenings/<screening>")
    def read_screening(scene, screening):
        return jsonify(film.screening(scene, screening))

    @bp.post("/scenes/<scene>/screenings/<screening>/replay")
    def replay_screening(scene, screening):
        return jsonify(film_analysis.reproduce(film, scene, film.screening(scene, screening)))

    @bp.get("/scenes/<scene>/screenings/<screening>/contact.png")
    def contact_image(scene, screening):
        result = film.screening(scene, screening)
        if result["operation"] != "contact":
            raise InputError("Choose a saved contact sheet.")
        frames = film_analysis.frozen_sources(film, scene, result["basis"]["sources"])
        return _download(film_analysis.contact_sheet(frames), "image/png", "source-contact-sheet.png")

    @bp.get("/scenes/<scene>/screenings/<screening>/witnesses.png")
    def witness_sheet(scene, screening):
        saved = film.screening(scene, screening)
        sources = saved["basis"]["sources"]
        if not 1 <= len(sources) <= 2:
            raise InputError("A witness sheet can show one or two saved source frames.")
        return _download(film_analysis.annotated_sheet(film_analysis.frozen_sources(film, scene, sources)),
                         "image/png", "frame-witnesses.png")

    @bp.post("/scenes/<scene>/edits/preview")
    def preview_edit(scene):
        data = _body()
        result = paper_edit.timeline(film, scene, data.get("rate"), data.get("clips"))
        return jsonify(timeline=result, total_frames=result[-1]["record_out_exclusive"])

    @bp.post("/scenes/<scene>/edits")
    def save_edit(scene):
        data = _body()
        rate = Rate.parse(data.get("rate"))
        result = paper_edit.timeline(film, scene, rate.name, data.get("clips"))
        return jsonify(film.save_edit(scene, data.get("title"), rate.name, result)), 201

    @bp.get("/scenes/<scene>/edits/<edit>")
    def read_edit(scene, edit):
        return jsonify(film.edit(scene, edit))

    @bp.post("/scenes/<scene>/edits/<edit>/verify")
    def verify_edit(scene, edit):
        return jsonify(paper_edit.source_verification(film, scene, film.edit(scene, edit)))

    def _generic_contract(scene, saved_edit):
        """Rule-only contract for a handover saved straight from Paper edit.

        The operator can later attach a full work-order contract (role
        grammar, signed effect promises); the engine always applies the same
        native-pixel thresholds and relation state machine.
        """
        actor_labels = []
        for clip in saved_edit["timeline"]:
            for key in clip.get("capture_ids", []):
                try:
                    witnesses = film.witnesses(key)
                except Exception:
                    continue
                for item in witnesses:
                    if item.get("kind") == "actor" and item.get("label") and item["label"] not in actor_labels:
                        actor_labels.append(item["label"])
        total = sum(int(clip.get("record_out_exclusive", 0)) - int(clip.get("record_in", 0))
                    for clip in saved_edit["timeline"])
        return {
            "version": 1,
            "title": saved_edit["title"],
            "actors": actor_labels or ["Actor A", "Actor B"],
            "thresholds": {"origin_gap_px": 4, "gaze_dx_px": 4, "reestablish_consecutive": 2},
            "total_frames": total,
            "rate": saved_edit.get("rate"),
            "segment_grammar": [],
            "commitments": [
                {"id": "total-frames", "kind": "total_frames", "label": "Total printed frames", "value": total},
                {"id": "rate", "kind": "rate", "label": "Native rate", "value": saved_edit.get("rate")},
                {"id": "relation-chain", "kind": "relation_chain", "label": "Screen relation chain"},
            ],
            "signed_promises": [],
            "alternatives": [],
        }

    @bp.get("/scenes/<scene>/handovers")
    def handovers_list(scene):
        workspaces.find_workspace(scene)
        return jsonify(handovers=film.records(scene)["handovers"])

    @bp.post("/scenes/<scene>/handovers")
    def handover_create(scene):
        workspaces.find_workspace(scene)
        data = _body()
        edit_id = text_value(data.get("edit_id"), "Adopted edit", 64)
        saved_edit = film.edit(scene, edit_id)
        supplied = data.get("contract")
        contract = mapping(supplied, "Continuity contract") if supplied is not None else _generic_contract(scene, saved_edit)
        title = text_value(data.get("title") or f'Continuity handover · {saved_edit["title"]}', "Handover title", 120)
        audit = handover.audit_saved_edit(film, scene, saved_edit, contract)
        record = film.save_handover(scene, saved_edit["id"], title, contract, audit)
        return jsonify(record), 201

    @bp.get("/scenes/<scene>/handovers/<handover_id>")
    def handover_read(scene, handover_id):
        return jsonify(film.handover(scene, handover_id))

    @bp.post("/scenes/<scene>/handovers/<handover_id>/verify")
    def handover_verify(scene, handover_id):
        workspaces.find_workspace(scene)
        record = film.handover(scene, handover_id)
        uploaded = request.files.get("package")
        if uploaded is None or not uploaded.filename:
            raise InputError("Choose an exported CutLedger source ZIP to re-verify.")
        raw = uploaded.stream.read(paper_edit.MAX_PACKAGE_BYTES + 1)
        report = handover.verify_package(film, scene, record, raw)
        review = film.save_handover_review(
            handover_id, report["verdict"], report["ordinary"], report,
            uploaded.filename or "returned-package.zip", report["package"].get("fingerprint"))
        return jsonify(review | {"report": report}), 201

    @bp.get("/scenes/<scene>/edits/<edit>/<artifact>")
    def edit_download(scene, edit, artifact):
        saved = film.edit(scene, edit)
        if artifact == "edit.edl":
            return _download(paper_edit.edl_text(saved), "text/plain", "cutledger.edl")
        if artifact == "shots.csv":
            return _download(paper_edit.shot_csv(saved), "text/csv", "shot-timeline.csv")
        if artifact == "edit.json":
            return jsonify(paper_edit.portable_manifest(saved))
        if artifact == "contact.png":
            return _download(paper_edit.edit_contact(film, scene, saved), "image/png", "edit-contact.png")
        if artifact == "evidence.zip":
            return _download(paper_edit.make_package(film, scene, saved), "application/zip", "edit-evidence.zip")
        raise InputError("Choose an available editorial delivery format.")

    @bp.post("/delivery/verify")
    def verify_delivery():
        uploaded = request.files.get("package")
        if uploaded is None:
            raise InputError("Choose an exported CutLedger ZIP.")
        return jsonify(paper_edit.inspect_package(uploaded.stream.read(paper_edit.MAX_PACKAGE_BYTES + 1)))

    app.register_blueprint(bp)
