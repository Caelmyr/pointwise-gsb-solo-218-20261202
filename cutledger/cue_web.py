"""HTTP routes for the cue-card subtitle handoff bench."""

from io import BytesIO

from flask import Blueprint, jsonify, request, send_file

from . import cue_workflow
from .cue_store import CueStore
from .paper_edit import MAX_PACKAGE_BYTES
from .values import InputError, integer, mapping


def _body():
    return mapping(request.get_json(silent=True) or {}, "Request")


def _download(raw, kind, name):
    return send_file(BytesIO(raw), mimetype=kind, as_attachment=True, download_name=name)


def register(app, workspaces, film):
    bp = Blueprint("cue", __name__, url_prefix="/api/film/scenes/<scene>")
    cues = CueStore(workspaces)
    app.extensions["cutledger-cues"] = cues

    @bp.post("/cue-exercise")
    def open_exercise(scene):
        return jsonify(cue_workflow.init_cue_exercise(film, workspaces)), 201

    @bp.get("/edits/<edit>/cue-locks")
    def list_locks(scene, edit):
        film.edit(scene, edit)
        return jsonify(locks=cues.locks(scene))

    @bp.post("/edits/<edit>/cue-analysis")
    def analyse(scene, edit):
        data = _body()
        return jsonify(cue_workflow.analyse(film, cues, workspaces, scene, edit, data))

    @bp.post("/edits/<edit>/cue-locks")
    def adopt(scene, edit):
        data = _body()
        return jsonify(cue_workflow.adopt(film, cues, workspaces, scene, edit, data)), 201

    @bp.get("/cue-locks/<lock>")
    def open_lock(scene, lock):
        return jsonify(cues.open(scene, lock))

    @bp.get("/cue-locks/<lock>/subtitles.vtt")
    def download_vtt(scene, lock):
        saved = cues.open(scene, lock)
        return _download(saved["vtt"].encode("utf-8"), "text/vtt", "cutledger-subtitles.vtt")

    @bp.post("/edits/<edit>/cue-delivery")
    def verify_delivery(scene, edit):
        uploaded = request.files.get("package")
        if uploaded is None or not uploaded.filename:
            raise InputError("Choose the returned lock ZIP with the WebVTT.")
        raw = uploaded.stream.read(MAX_PACKAGE_BYTES + 1)
        window = None
        form_window = (request.form.get("window_first"), request.form.get("window_last"))
        if form_window[0] is not None and form_window[1] is not None:
            edit_row = film.edit(scene, edit)
            frame_count = sum(clip["record_out_exclusive"] - clip["record_in"] for clip in edit_row["timeline"])
            first = integer(form_window[0], "Permission first frame", 0, frame_count - 1)
            last = integer(form_window[1], "Permission last frame", first, frame_count - 1)
            window = (first, last)
        return jsonify(cue_workflow.verify_delivery(film, cues, workspaces, scene, edit, raw, window))

    app.register_blueprint(bp)
