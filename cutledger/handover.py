"""Continuity handover contracts and return-package re-verification.

A handover binds one adopted Paper edit to a work-order contract: the two
contracted actors, the original-pixel thresholds (origin separation and
horizontal gaze displacement, both in native original pixels), the number of
consecutive two-person frames required to re-establish a reversed screen
relationship, and the signed practical-effect promises.

The audit is deliberately conservative and evidence-first:

* actor origins and marked eyelines are the workbench witnesses already tied to
  each original frame and its independent support mask;
* direction evidence only counts when both native endpoints are supported and
  the horizontal displacement reaches the contract margin (default 4 px);
* a left/right relationship is established from a frame where both contracted
  actors have *measured* origins at least the margin apart;
* the relationship only changes after a run of ``reestablish_consecutive``
  consecutive frames that each show both actors with one consistent order;
* empty / single-person inserts never clear the standing relationship;
* practical effects (the live purple Reply lamp) are re-read from the actual
  packaged original pixels with connected-colour detection.

The same audit runs over the saved adopted cut and over every ZIP the editor
returns, so a return can use other frames permitted by the work order while
still having to keep the signed promises.
"""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import numpy as np
from PIL import Image
from scipy.ndimage import find_objects, label

from . import paper_edit
from .store import json_text
from .values import InputError, mapping, now_iso, sequence, text_value

HANDOVER_FORMAT = "cutledger.handover.v1"
AUDIT_FORMAT = "cutledger.handover-audit.v1"

DEFAULT_GAP_PX = 4
DEFAULT_GAZE_DX_PX = 4
DEFAULT_CONSECUTIVE = 2

PURPLE_REPLY_SAMPLE = [206, 109, 218]
PURPLE_TOLERANCE = 40
PURPLE_MIN_PIXELS = 9

VERDICT_ACCEPTED = "accepted"
VERDICT_REJECTED = "rejected"


# ---------------------------------------------------------------------------
# Pixel re-reads
# ---------------------------------------------------------------------------

def colour_candidates(rgb, valid, sample, tolerance, minimum):
    """Connected original-pixel regions close to ``sample`` (native pixels)."""
    ref = np.asarray(sample, dtype=np.int16)
    near = np.max(np.abs(rgb.astype(np.int16) - ref[None, None, :]), axis=2) <= int(tolerance)
    tagged, _ = label(near & np.asarray(valid, dtype=bool))
    candidates = []
    for index, (ys, xs) in enumerate(find_objects(tagged), 1):
        yy, xx = np.nonzero(tagged[ys, xs] == index)
        if len(xx) < int(minimum):
            continue
        cx = float(xs.start + xx.mean())
        cy = float(ys.start + yy.mean())
        candidates.append({
            "box": [int(xs.start), int(ys.start), int(xs.stop - 1), int(ys.stop - 1)],
            "pixels": int(len(xx)),
            "centre": [round(cx, 2), round(cy, 2)],
        })
    candidates.sort(key=lambda item: (-item["pixels"], item["box"]))
    return candidates


def _pixel_at(rgb, valid, x, y):
    h, w = valid.shape
    if not (0 <= int(x) < w and 0 <= int(y) < h):
        return None, False
    x, y = int(x), int(y)
    supported = bool(valid[y, x])
    return rgb[y, x].tolist() if supported else None, supported


# ---------------------------------------------------------------------------
# Package decoding
# ---------------------------------------------------------------------------

def read_package(data):
    """Validate structurally (ordinary source check) and decode its planes."""
    ordinary = paper_edit.inspect_package(data)
    with ZipFile(BytesIO(data)) as root:
        manifest = json.loads(root.read(paper_edit.MANIFEST_NAME))
        planes = {}
        for key, evidence in manifest.get("source_evidence", {}).items():
            with Image.open(BytesIO(root.read(evidence["original"]))) as photo:
                rgb = np.asarray(photo.convert("RGB"), dtype=np.uint8)
            with Image.open(BytesIO(root.read(evidence["support"]))) as mask_photo:
                valid = np.asarray(mask_photo.convert("L"), dtype=np.uint8) >= 128
            planes[key] = {
                "rgb": rgb,
                "valid": valid,
                "slate": evidence.get("slate"),
                "source_frame": evidence.get("frame"),
            }
        rows = manifest.get("timeline", [])
    return ordinary, manifest, rows, planes


# ---------------------------------------------------------------------------
# Frame evidence
# ---------------------------------------------------------------------------

def _witness_index(witnesses, kind):
    groups = {}
    for item in witnesses:
        if item.get("kind") == kind:
            groups.setdefault(item.get("label", ""), []).append(item)
    return groups


def build_frame_report(*, capture_id, slate, source_frame_number, plane, witnesses, contract):
    """Combine the marked witnesses with a direct re-read of one original frame."""
    rgb = plane["rgb"]
    valid = plane["valid"]
    actors = contract.get("actors", [])
    thresholds = contract.get("thresholds", {})
    gaze_margin = int(thresholds.get("gaze_dx_px", DEFAULT_GAZE_DX_PX))

    actor_groups = _witness_index(witnesses, "actor")
    eyeline_groups = _witness_index(witnesses, "eyeline")
    effect_groups = _witness_index(witnesses, "effect")

    actor_marks = {}
    for actor in actors:
        group = actor_groups.get(actor, [])
        chosen = next((item for item in group if item.get("usable")), group[0] if group else None)
        if chosen is None:
            actor_marks[actor] = {"present": False}
            continue
        x, y = chosen["point"]
        package_rgb, supported = _pixel_at(rgb, valid, x, y)
        mark = {
            "present": True,
            "point": [int(x), int(y)],
            "supported": bool(chosen.get("usable") and supported),
            "witness_supported": bool(chosen.get("usable")),
            "package_supported": supported,
            "rgb": package_rgb,
            "witness_version": chosen.get("version"),
            "note": chosen.get("note", ""),
        }
        samples = (contract.get("origin_samples") or {}).get(actor)
        if samples:
            mark["colour_markers"] = colour_candidates(
                rgb, valid, samples,
                int(contract.get("origin_tolerance", 18)),
                int(contract.get("origin_min_pixels", 9)),
            )[:6]
        actor_marks[actor] = mark

    eyelines = []
    for actor, group in eyeline_groups.items():
        chosen = next((item for item in group if item.get("usable")), group[0] if group else None)
        if chosen is None or "target" not in chosen:
            continue
        px, py = chosen["point"]
        tx, ty = chosen["target"]
        point_rgb, point_ok = _pixel_at(rgb, valid, px, py)
        target_rgb, target_ok = _pixel_at(rgb, valid, tx, ty)
        dx = int(tx) - int(px)
        dy = int(ty) - int(py)
        if dx >= gaze_margin:
            direction = "right"
        elif dx <= -gaze_margin:
            direction = "left"
        else:
            direction = "neutral"
        eyelines.append({
            "actor": actor,
            "point": [int(px), int(py)],
            "target": [int(tx), int(ty)],
            "dx": dx,
            "dy": dy,
            "direction": direction,
            "usable": bool(chosen.get("usable") and point_ok and target_ok),
            "point_supported": point_ok,
            "target_supported": target_ok,
            "point_rgb": point_rgb,
            "target_rgb": target_rgb,
            "note": chosen.get("note", ""),
        })

    effects = []
    for label, group in effect_groups.items():
        chosen = group[-1]
        x, y = chosen["point"]
        pixel_rgb, supported = _pixel_at(rgb, valid, x, y)
        effects.append({
            "label": label,
            "point": [int(x), int(y)],
            "note": chosen.get("note", ""),
            "supported": bool(chosen.get("usable") and supported),
            "rgb": pixel_rgb,
        })

    lamp = None
    lamp_contract = next((c for c in contract.get("commitments", [])
                          if c.get("kind") == "effect_coframe"), None)
    if lamp_contract:
        markers = colour_candidates(
            rgb, valid,
            lamp_contract.get("sample", PURPLE_REPLY_SAMPLE),
            int(lamp_contract.get("tolerance", PURPLE_TOLERANCE)),
            int(lamp_contract.get("min_pixels", PURPLE_MIN_PIXELS)),
        )
        site = lamp_contract.get("site")
        near_site = None
        if site and markers:
            sx, sy = site
            near_site = sorted(markers, key=lambda m: (m["centre"][0] - sx) ** 2 + (m["centre"][1] - sy) ** 2)[0]
        lamp = {
            "sample": lamp_contract.get("sample", PURPLE_REPLY_SAMPLE),
            "marker_count": len(markers),
            "markers": markers[:8],
            "near_site_marker": near_site,
            "site_rgb": _pixel_at(rgb, valid, *site)[0] if site else None,
            "lit": bool(markers),
        }

    return {
        "capture_id": capture_id,
        "slate": slate,
        "source_frame": int(source_frame_number),
        "support_fraction": round(float(valid.mean()), 5),
        "actor_marks": actor_marks,
        "eyelines": eyelines,
        "effects": effects,
        "reply_lamp": lamp,
    }


# ---------------------------------------------------------------------------
# Role classification
# ---------------------------------------------------------------------------

def _slate_role_map(contract):
    mapping = {}
    for segment in contract.get("segment_grammar", []):
        for slate in segment.get("slates", []):
            mapping[slate] = segment.get("role")
    return mapping


def assign_roles(rows, contract):
    """Attach a work-order role to each timeline span.

    The adopted creation audit may carry an explicit ``role_by_edit_index``;
    returned packages are classified by the contract's slate grammar.
    """
    role_map = _slate_role_map(contract)
    explicit = contract.get("role_by_edit_index", {})
    clips = []
    for row in rows:
        index = int(row["edit_index"])
        role = explicit.get(str(index)) or explicit.get(index) or role_map.get(row.get("slate"), "unknown")
        clips.append({"row": row, "role": role})
    return clips


# ---------------------------------------------------------------------------
# Relation-chain audit
# ---------------------------------------------------------------------------

def _side_for_order(order, actors):
    return {actor: ("left" if i == 0 else "right") for i, actor in enumerate(order)}


def _frame_two_person(frame, actors, gap_min):
    marks = frame["actor_marks"]
    supported = {}
    unsupported = []
    for actor in actors:
        mark = marks.get(actor)
        if mark is None or not mark.get("present"):
            continue  # actor not in this frame at all
        if mark.get("supported"):
            supported[actor] = mark["point"][0]
        else:
            unsupported.append(actor)
    if len(supported) == len(actors) and not unsupported:
        order = tuple(sorted(actors, key=lambda a: (supported[a], a)))
        gap = abs(supported[order[0]] - supported[order[1]]) if len(order) >= 2 else 0
        if gap >= gap_min:
            return {"ok": True, "order": order, "gap": int(gap), "unsupported": []}
        return {"ok": False, "reason": "origin_gap_below_margin", "gap": int(gap), "order": order,
                "unsupported": []}
    return {"ok": False, "reason": "origin_evidence_missing", "unsupported": unsupported,
            "seen_actors": sorted(supported) + unsupported}


def audit_timeline(rows, evidence, contract, *, rate=None):
    """Run the screen-relationship state machine and the signed promises."""
    actors = list(contract.get("actors", []))
    thresholds = contract.get("thresholds", {})
    gap_min = int(thresholds.get("origin_gap_px", DEFAULT_GAP_PX))
    gaze_margin = int(thresholds.get("gaze_dx_px", DEFAULT_GAZE_DX_PX))
    consecutive_need = int(thresholds.get("reestablish_consecutive", DEFAULT_CONSECUTIVE))

    findings = []

    def add(severity, code, message, **details):
        finding = {"severity": severity, "code": code, "message": message}
        finding.update(details)
        findings.append(finding)
        return finding

    clips_out = []
    relation = None  # actor -> "left" | "right"
    relation_trace = []

    for assigned in assign_roles(rows, contract):
        row = assigned["row"]
        role = assigned["role"]
        clip_index = int(row["edit_index"])
        slate = row.get("slate")
        first = int(row.get("first", 0))
        capture_ids = list(row.get("capture_ids", []))
        frames = [evidence[key] for key in capture_ids if key in evidence]
        relation_before = deepcopy(relation)

        frame_analysis = []
        for offset, frame in enumerate(frames):
            source_number = first + offset + 1  # source frames are 1-based
            frame["source_frame"] = source_number
            frame_analysis.append(_frame_two_person(frame, actors, gap_min))

        transitions = []

        # 1) Opening establishment: the first two-person evidence sets the relation.
        if relation is None:
            qualifying = [(j, q) for j, q in enumerate(frame_analysis) if q["ok"]]
            if qualifying:
                order0 = qualifying[0][1]["order"]
                inconsistent = [q for _, q in qualifying if q["order"] != order0]
                relation = _side_for_order(order0, actors)
                transitions.append({
                    "type": "establish",
                    "frames": [frames[j]["source_frame"] for j, q in qualifying],
                    "order": list(order0),
                    "relation": deepcopy(relation),
                    "gaps": [q["gap"] for _, q in qualifying],
                })
                if inconsistent:
                    add("error", "opening_order_inconsistent",
                        f"{slate} 开场各格两人左右顺序不一致，无法确定开场关系。",
                        slate=slate, edit_index=clip_index)
            else:
                add("error", "opening_relation_not_established",
                    f"{slate} 开场没有任何一格同时实测到两位演员原点且横差≥{gap_min}原像素，"
                    "开场左右关系不能成立。",
                    slate=slate, edit_index=clip_index)

        # 2) Re-establishment runs: >= N consecutive qualifying two-person frames,
        #    one consistent order.
        run_start = 0
        runs = []
        for j, q in enumerate(frame_analysis + [{"ok": False}], start=0):
            if q.get("ok"):
                continue
            if j > run_start:
                run_frames = list(range(run_start, j))
                orders = {frame_analysis[k]["order"] for k in run_frames}
                runs.append((run_start, j - 1, run_frames, next(iter(orders)) if len(orders) == 1 else None,
                             len(orders) == 1))
            run_start = j + 1
        for start_j, end_j, run_frames, order, consistent in runs:
            length = len(run_frames)
            frame_numbers = [frames[k]["source_frame"] for k in run_frames]
            gaps = [frame_analysis[k]["gap"] for k in run_frames]
            if not consistent:
                add("error", "reestablish_order_inconsistent",
                    f"{slate} 第{frame_numbers[0]}–{frame_numbers[-1]}格虽然连续看到两人，"
                    "但左右顺序不一致，不能据此更换左右关系。",
                    slate=slate, frames=frame_numbers)
                continue
            if length >= consecutive_need:
                new_relation = _side_for_order(order, actors)
                changed = relation != new_relation
                transitions.append({
                    "type": "reestablish" if changed else "confirm",
                    "frames": frame_numbers,
                    "order": list(order),
                    "gaps": gaps,
                    "consecutive": length,
                    "relation_before": deepcopy(relation),
                    "relation_after": deepcopy(new_relation),
                })
                if changed:
                    relation = new_relation
            else:
                add("gap", "reestablish_run_too_short",
                    f"{slate} 第{frame_numbers[0]}–{frame_numbers[-1]}格只有 {length} 格连续双人实测"
                    f"（需要至少 {consecutive_need} 格），不足以向观众重新交代左右；原有关系继续。",
                    slate=slate, frames=frame_numbers, required=consecutive_need)

        # 3) Per-frame evidence gaps (unsupported / sub-margin origins).
        for j, q in enumerate(frame_analysis):
            frame = frames[j]
            if q.get("reason") == "origin_evidence_missing":
                for actor in q.get("unsupported", []):
                    mark = frame["actor_marks"].get(actor, {})
                    point = mark.get("point")
                    add("gap", "origin_without_support",
                        f"{slate} 原片第 {frame['source_frame']} 格 · {actor} 的演员原点 "
                        f"{point} 未通过实拍支持（蒙版排除或无读数），该点不能当方向证据，"
                        f"需补这一帧 {actor} 的原点实测。",
                        slate=slate, frame=frame["source_frame"], actor=actor, point=point,
                        capture_id=frame["capture_id"])
            elif q.get("reason") == "origin_gap_below_margin":
                add("gap", "origin_gap_below_margin",
                    f"{slate} 原片第 {frame['source_frame']} 格两位演员原点横差仅 {q.get('gap')} "
                    f"原像素（< {gap_min}），不能作为现场左右关系证据。",
                    slate=slate, frame=frame["source_frame"], gap=q.get("gap"))

        # 4) Eyeline direction versus the relation in force for that frame.
        for j, frame in enumerate(frames):
            q = frame_analysis[j]
            for ey in frame["eyelines"]:
                actor = ey["actor"]
                if actors and actor not in actors:
                    continue
                if not ey["usable"]:
                    add("gap", "eyeline_without_support",
                        f"{slate} 原片第 {frame['source_frame']} 格 · {actor} 视线端点 "
                        f"{ey['point']}→{ey['target']} 存在无支持像素，不能当方向证据。",
                        slate=slate, frame=frame["source_frame"], actor=actor)
                    continue
                if ey["direction"] == "neutral":
                    add("gap", "eyeline_horizontal_delta_below_margin",
                        f"{slate} 原片第 {frame['source_frame']} 格 · {actor} 横向视线差 "
                        f"dx={ey['dx']} 原像素（绝对值<{gaze_margin}），按工单不能当方向证据。",
                        slate=slate, frame=frame["source_frame"], actor=actor, dx=ey["dx"])
                    continue
                other_actors = [a for a in actors if a != actor] or [a for a in frame["actor_marks"] if a != actor]
                if q.get("ok"):
                    local_relation = _side_for_order(q["order"], actors)
                    expected_side = local_relation.get(other_actors[0]) if other_actors else None
                elif relation is not None and other_actors:
                    expected_side = relation.get(other_actors[0])
                else:
                    expected_side = None
                if expected_side is None:
                    continue
                expected_direction = "right" if expected_side == "right" else "left"
                ey["expected_direction"] = expected_direction
                ey["relation_basis"] = "frame-two-shot-order" if q.get("ok") else "standing-relation"
                if ey["direction"] != expected_direction:
                    other = other_actors[0]
                    add("error", "eyeline_conflicts_relation",
                        f"{slate} 原片第 {frame['source_frame']} 格 · {actor} 实测横向视线朝"
                        f"{'画右' if ey['direction'] == 'right' else '画左'}（dx={ey['dx']}px，"
                        f"{ey['point']}→{ey['target']}），但当前关系里 {other} 在"
                        f"{'画右' if expected_side == 'right' else '画左'}，视线必须朝"
                        f"{'画右' if expected_direction == 'right' else '画左'}；"
                        "前后交切不能各挑一套左右。",
                        slate=slate, frame=frame["source_frame"], actor=actor,
                        gaze_direction=ey["direction"], gaze_dx=ey["dx"],
                        expected_direction=expected_direction, other_actor=other,
                        other_side=expected_side, point=ey["point"], target=ey["target"],
                        capture_id=frame["capture_id"])
                else:
                    ey["check"] = "matches-relation"

        clip_out = {
            "edit_index": clip_index,
            "role": role,
            "slate": slate,
            "title": row.get("camera") and row.get("slate"),
            "first_source_frame": first + 1,
            "last_source_frame": first + len(capture_ids),
            "frame_count": len(capture_ids),
            "capture_ids": capture_ids,
            "source_timecodes": row.get("source_timecodes", []),
            "relation_before": relation_before,
            "relation_after": deepcopy(relation),
            "transitions": transitions,
            "frames": frames,
        }
        clips_out.append(clip_out)
        relation_trace.append({"edit_index": clip_index, "slate": slate, "role": role,
                               "relation": deepcopy(relation)})

    # 5) Declarative signed commitments.
    promise_results = evaluate_commitments(contract, clips_out, rows, rate, findings)
    relation_errors = [f for f in findings if f["severity"] == "error"
                       and f["code"] in ("eyeline_conflicts_relation", "opening_relation_not_established",
                                         "opening_order_inconsistent", "reestablish_order_inconsistent")]
    relation_ok = not relation_errors
    promises_ok = all(p["status"] == "met" for p in promise_results if p["kind"] != "relation_chain")
    chain_promise = next((p for p in promise_results if p["kind"] == "relation_chain"), None)
    if chain_promise is not None:
        chain_promise["status"] = "met" if relation_ok else "unmet"
        chain_promise["evidence"] = {"error_count": len(relation_errors),
                                     "findings": [f["message"] for f in relation_errors]}
        promises_ok = promises_ok and relation_ok

    verdict = VERDICT_ACCEPTED if relation_ok and promises_ok else VERDICT_REJECTED
    return {
        "format": AUDIT_FORMAT,
        "checked_at": now_iso(),
        "rate": rate,
        "thresholds": {"origin_gap_px": gap_min, "gaze_dx_px": gaze_margin,
                       "reestablish_consecutive": consecutive_need},
        "actors": actors,
        "clips": clips_out,
        "relation_trace": relation_trace,
        "findings": findings,
        "finding_counts": {
            "error": sum(1 for f in findings if f["severity"] == "error"),
            "gap": sum(1 for f in findings if f["severity"] == "gap"),
            "info": sum(1 for f in findings if f["severity"] == "info"),
        },
        "promises": promise_results,
        "relation_ok": relation_ok,
        "promises_ok": promises_ok,
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# Commitments
# ---------------------------------------------------------------------------

def _clip_by_role(clips, role):
    return [c for c in clips if c["role"] == role]


def evaluate_commitments(contract, clips, rows, rate, findings):
    results = []
    total_frames = sum(int(c["frame_count"]) for c in clips)
    for commitment in contract.get("commitments", []):
        kind = commitment.get("kind")
        cid = commitment.get("id", kind)
        label = commitment.get("label", cid)
        result = {"id": cid, "kind": kind, "label": label, "status": "met", "evidence": {}}

        if kind == "total_frames":
            wanted = int(commitment["value"])
            result["status"] = "met" if total_frames == wanted else "unmet"
            result["evidence"] = {"frames": total_frames, "required": wanted}
            if result["status"] != "met":
                findings.append({"severity": "error", "code": "total_length_mismatch",
                                 "message": f"成片总长 {total_frames} 格，工单要求正好 {wanted} 格。",
                                 "actual": total_frames, "required": wanted})
        elif kind == "rate":
            wanted = str(commitment["value"])
            result["status"] = "met" if str(rate) == wanted else "unmet"
            result["evidence"] = {"rate": rate, "required": wanted}
        elif kind == "span_exact":
            role = commitment["role"]
            matches = [c for c in _clip_by_role(clips, role)
                       if c["slate"] == commitment.get("slate")
                       and c["first_source_frame"] == int(commitment["first"]) + 1
                       and c["last_source_frame"] == int(commitment["last"]) + 1]
            result["status"] = "met" if matches else "unmet"
            result["evidence"] = {"required": commitment,
                                  "matching_clips": [{"edit_index": c["edit_index"], "slate": c["slate"],
                                                      "frames": [c["first_source_frame"], c["last_source_frame"]]}
                                                     for c in _clip_by_role(clips, role)]}
            if result["status"] != "met":
                findings.append({"severity": "error", "code": "span_commitment_missed",
                                 "message": f"承诺镜头 {label} 未按工单原格出现：要求 {commitment.get('slate')} "
                                            f"第 {int(commitment['first']) + 1}–{int(commitment['last']) + 1} 格。",
                                 "commitment": cid})
        elif kind == "span_window":
            role = commitment["role"]
            candidates = [c for c in _clip_by_role(clips, role) if c["slate"] == commitment.get("slate")]
            ok = any(int(commitment.get("min_length", 1)) <= c["frame_count"]
                     <= int(commitment.get("max_length", 99))
                     and (commitment.get("first_ordinal") is None
                          or c["first_source_frame"] == int(commitment["first_ordinal"]) + 1)
                     for c in candidates)
            result["status"] = "met" if ok else "unmet"
            result["evidence"] = {"required": commitment,
                                  "clips": [{"slate": c["slate"], "first": c["first_source_frame"],
                                             "last": c["last_source_frame"], "frames": c["frame_count"]}
                                            for c in candidates]}
        elif kind == "role_span_limit":
            role = commitment["role"]
            role_clips = _clip_by_role(clips, role)
            ok = (len(role_clips) <= int(commitment.get("max_spans", 1))
                  and all(c["frame_count"] <= int(commitment.get("max_length", 2)) for c in role_clips))
            result["status"] = "met" if ok else "unmet"
            result["evidence"] = {"clips": len(role_clips),
                                  "max_spans": commitment.get("max_spans"),
                                  "lengths": [c["frame_count"] for c in role_clips]}
            if not ok:
                findings.append({"severity": "error", "code": "bridge_limit_violated",
                                 "message": f"{label}：台词与反应之间最多一段连续 {commitment.get('max_length')} 格插镜。",
                                 "commitment": cid})
        elif kind == "reaction_span":
            candidates_slates = commitment.get("candidates", [])
            reaction_clips = [c for c in _clip_by_role(clips, "reaction")
                               if not candidates_slates or c["slate"] in candidates_slates]
            ok = any(c["frame_count"] == int(commitment.get("length", 4)) for c in reaction_clips)
            result["status"] = "met" if ok else "unmet"
            result["evidence"] = {"reaction_clips": [{"slate": c["slate"],
                                                      "frames": c["frame_count"],
                                                      "range": [c["first_source_frame"], c["last_source_frame"]]}
                                                     for c in reaction_clips]}
        elif kind == "effect_coframe":
            reaction_slate = commitment.get("reaction_slate")
            reaction_clips = [c for c in _clip_by_role(clips, "reaction")
                               if c["slate"] == reaction_slate]
            coframes = []
            if reaction_clips:
                for clip in reaction_clips:
                    for frame in clip["frames"]:
                        mark = frame["actor_marks"].get(commitment.get("actor", "Eli"), {})
                        lamp = frame.get("reply_lamp") or {}
                        actor_seen = bool(mark.get("supported"))
                        lamp_lit = bool(lamp.get("lit"))
                        if actor_seen and lamp_lit:
                            coframes.append({
                                "slate": frame["slate"],
                                "frame": frame["source_frame"],
                                "actor_point": mark.get("point"),
                                "lamp_markers": lamp.get("markers", [])[:3],
                                "lamp_site_rgb": lamp.get("site_rgb"),
                            })
            required_min = int(commitment.get("min_frames", 1))
            result["status"] = "met" if len(coframes) >= required_min else "unmet"
            result["evidence"] = {"reaction_slate": reaction_slate, "actor": commitment.get("actor"),
                                  "coframe_frames": coframes, "required_min_frames": required_min,
                                  "note": "B01 必须有 Eli 与实亮紫色 Reply lamp 同框；A03 等其他反应没有这枚灯。"}
            if result["status"] != "met":
                if not reaction_clips:
                    findings.append({"severity": "error", "code": "reply_lamp_promise_missing_reaction",
                                     "message": f"本次签下的接话反应要求 {reaction_slate} 中 {commitment.get('actor')} "
                                                 "与实亮紫色 Reply lamp 同框；返单的反应镜头不是 "
                                                 f"{reaction_slate}，该承诺未保住（A03 能接回同一侧但看不见这枚灯）。",
                                     "commitment": cid})
                else:
                    findings.append({"severity": "error", "code": "reply_lamp_coframe_absent",
                                     "message": f"{reaction_slate} 反应段内没有任何一格同时读到 {commitment.get('actor')} "
                                                "实测原点与实亮紫色 Reply lamp，接话反应承诺不成立。",
                                     "commitment": cid})
        elif kind == "relation_chain":
            result["status"] = "met"  # finalized after the engine runs
        else:
            result["status"] = "met"
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# Store-backed audits
# ---------------------------------------------------------------------------

def _evidence_from_store(film, workspace_id, rows, contract):
    evidence = {}
    for row in rows:
        for key in row.get("capture_ids", []):
            try:
                take, ordinal, capture, frame = film.film_frame(key, workspace_id)
                witnesses = film.witnesses(key, frame)
            except Exception as exc:  # a cited frame is not in this library
                raise InputError(f"Handover evidence frame {key} is not present in the workbench library: {exc}") from exc
            plane = {"rgb": frame.rgb, "valid": frame.valid}
            evidence[key] = build_frame_report(
                capture_id=key, slate=take["slate"], source_frame_number=ordinal + 1,
                plane=plane, witnesses=witnesses, contract=contract)
    return evidence


def audit_saved_edit(film, workspace_id, edit, contract):
    contract = mapping(contract, "Handover contract")
    contract.setdefault("actors", ["Mira", "Eli"])
    contract.setdefault("thresholds", {})
    rows = edit["timeline"]
    evidence = _evidence_from_store(film, workspace_id, rows, contract)
    return audit_timeline(rows, evidence, contract, rate=edit.get("rate"))


def verify_package(film, workspace_id, handover, data):
    """Ordinary source verification first, then the contract continuity re-read."""
    contract = handover["contract"] if isinstance(handover, dict) else handover["contract"]
    ordinary_error = None
    try:
        ordinary = paper_edit.inspect_package(data)
    except InputError as exc:
        ordinary = {"valid": False, "error": str(exc)}
        ordinary_error = str(exc)

    package_info = {"title": None, "fingerprint": None, "frame_count": None, "unique_originals": None}
    audit = None
    if ordinary_error is None:
        ordinary_summary, manifest, rows, planes = read_package(data)
        package_info = {"title": manifest.get("title"), "fingerprint": manifest.get("fingerprint"),
                        "frame_count": ordinary_summary.get("frame_count"),
                        "unique_originals": ordinary_summary.get("unique_originals")}
        evidence = {}
        for row in rows:
            for key in row.get("capture_ids", []):
                plane = planes.get(key)
                if plane is None:
                    raise InputError(f"Package is missing decoded plane for {key}.")
                try:
                    _, ordinal, _, frame = film.film_frame(key, workspace_id)
                    witnesses = film.witnesses(key, frame)
                except Exception:
                    witnesses = []
                evidence[key] = build_frame_report(
                    capture_id=key, slate=row.get("slate"),
                    source_frame_number=row.get("first", 0) + 1,
                    plane=plane, witnesses=witnesses, contract=contract)
        audit = audit_timeline(rows, evidence, contract, rate=manifest.get("rate"))
    else:
        audit = {
            "format": AUDIT_FORMAT, "checked_at": now_iso(), "clips": [], "findings": [],
            "finding_counts": {"error": 0, "gap": 0, "info": 0}, "promises": [],
            "relation_ok": False, "promises_ok": False, "verdict": VERDICT_REJECTED,
            "note": "Ordinary source verification failed; continuity re-read was not attempted.",
        }

    verdict = VERDICT_ACCEPTED if ordinary.get("valid") and audit.get("verdict") == VERDICT_ACCEPTED else VERDICT_REJECTED
    return {"ordinary": ordinary, "audit": audit, "package": package_info, "verdict": verdict,
            "handover_id": handover.get("id") if isinstance(handover, dict) else None}


def contract_fingerprint(contract):
    return sha256(json_text(contract).encode("utf-8")).hexdigest()


def audit_fingerprint(audit):
    return sha256(json_text(audit).encode("utf-8")).hexdigest()
