"""Hand-assembled straight cuts and source-addressed editorial interchange."""

import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from .demo import png
from .film_analysis import contact_sheet, source_list
from .film_time import Rate, read_timecode_range
from .store import json_text
from .values import InputError, integer, mapping, sequence


EDIT_FORMAT = "cutledger.paper-edit.v1"
MANIFEST_NAME = "cutledger-edit.json"
MAX_CUTS = 16
MAX_EDIT_FRAMES = 72
MAX_PACKAGE_BYTES = 25 * 1024**2


def timeline(store, workspace, rate_name, spans):
    edit_rate = Rate.parse(rate_name)
    timing = []
    position = 0
    for index, span in enumerate(sequence(spans, "Timeline clips", 1, MAX_CUTS), 1):
        card = mapping(span, "Timeline clip")
        take = store.find_take(card.get("take_id"), workspace)
        if take["rate"] != edit_rate.name:
            raise InputError("The paper edit uses one native rate. Conform a differently rated source before adding it here.")
        first = integer(card.get("first"), "First source frame", 0, len(take["frames"]) - 1)
        last = integer(card.get("last"), "Last source frame", first, len(take["frames"]) - 1)
        frames = take["frames"][first:last + 1]
        source_names = [frame["timecode"] for frame in frames]
        timing.append({"edit_index": index, "take_id": take["id"], "slate": take["slate"], "camera": take["camera"],
                       "first": first, "last": last, "record_in": position, "record_out_exclusive": position + len(frames),
                       "capture_ids": [frame["capture_id"] for frame in frames], "frame_hashes": [frame["frame_hash"] for frame in frames],
                       "source_timecodes": source_names, **read_timecode_range(take, first, last)})
        position += len(frames)
        if position > MAX_EDIT_FRAMES:
            raise InputError("An edit can include at most 72 printed frames.")
    return timing


def source_verification(store, workspace, edit):
    spans = [{"take_id": clip["take_id"], "first": clip["first"], "last": clip["last"]} for clip in edit["timeline"]]
    current = timeline(store, workspace, edit["rate"], spans)
    rows = []
    for recorded, actual in zip(edit["timeline"], current, strict=True):
        changed = [i + recorded["first"] for i, (old, new) in enumerate(zip(recorded["frame_hashes"], actual["frame_hashes"], strict=True)) if old != new]
        rows.append({"edit_index": recorded["edit_index"], "slate": actual["slate"], "changed_original_frame_indices": changed,
                     "match": recorded == actual})
    return {"match": all(row["match"] for row in rows), "spans": rows, "frame_count": current[-1]["record_out_exclusive"]}


def edl_text(edit):
    rate = Rate.parse(edit["rate"])
    title = " ".join(edit["title"].splitlines())
    result = [f"TITLE: {title}", f"FCM: {'DROP FRAME' if rate.skipped else 'NON-DROP FRAME'}", ""]
    for clip in edit["timeline"]:
        reel = re.sub(r"[^A-Z0-9]", "", clip["slate"].upper()) or "AX"
        reel = f'{reel[:4]}{clip["edit_index"]:03}'
        event = (f'{clip["edit_index"]:03d}  {reel:<8} V     C        {clip["source_in"]} {clip["source_out_exclusive"]} '
                 f'{rate.timecode(clip["record_in"])} {rate.timecode(clip["record_out_exclusive"])}')
        result.extend([event, f'* SOURCE SLATE: {clip["slate"]}', f'* CUTLEDGER TAKE: {clip["take_id"]}', ""])
    return "\n".join(result).encode("utf-8")


def shot_csv(edit):
    output = StringIO(newline="")
    rate = Rate.parse(edit["rate"])
    writer = csv.writer(output)
    writer.writerow(["edit", "slate", "take", "camera", "source_in", "source_out_exclusive", "record_in", "record_out_exclusive", "frame_count"])
    for clip in edit["timeline"]:
        writer.writerow([clip["edit_index"], clip["slate"], clip["take_id"], clip["camera"], clip["source_in"], clip["source_out_exclusive"],
            rate.timecode(clip["record_in"]), rate.timecode(clip["record_out_exclusive"]), clip["frames"]])
    return output.getvalue().encode("utf-8")


def _bytes(value):
    return json_text(value).encode("utf-8")


def _sha(raw):
    return sha256(raw).hexdigest()


def portable_manifest(edit):
    return {"schema": EDIT_FORMAT, "title": edit["title"], "rate": edit["rate"], "id": edit["id"],
            "timeline": edit["timeline"], "fingerprint": edit["fingerprint"]}


def make_package(store, workspace, edit):
    manifest = portable_manifest(edit)
    source_check = source_verification(store, workspace, edit)
    if not source_check["match"]:
        raise InputError("Current originals differ from the saved cut list.")
    frame_ids = list(dict.fromkeys(key for clip in edit["timeline"] for key in clip["capture_ids"]))
    evidence = {}
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=3) as root:
        for key in frame_ids:
            take, ordinal, capture, frame = store.film_frame(key, workspace)
            source = frame.source_bytes or png(frame.rgb)
            support = frame.support_bytes or png(frame.valid.astype("uint8") * 255)
            photo_path = f"frames/{key}.source"
            support_path = f"frames/{key}.mask"
            root.writestr(photo_path, source)
            root.writestr(support_path, support)
            evidence[key] = {"slate": take["slate"], "frame": ordinal, "capture_hash": capture.frame_hash,
                "original": photo_path, "original_sha256": _sha(source), "support": support_path, "support_sha256": _sha(support)}
            if output.tell() > MAX_PACKAGE_BYTES:
                raise InputError("This source delivery is over the 25 MiB package budget. Export the EDL or a shorter edit.")
        root.writestr("edit.edl", edl_text(edit))
        root.writestr("shots.csv", shot_csv(edit))
        root.writestr(MANIFEST_NAME, _bytes(manifest | {"source_evidence": evidence}))
    if output.tell() > MAX_PACKAGE_BYTES:
        raise InputError("This package exceeds the 25 MiB delivery budget.")
    return output.getvalue()


def _package_document(root):
    items = root.infolist()
    names = {item.filename for item in items}
    if len(names) != len(items) or len(names) > MAX_EDIT_FRAMES * 2 + 3:
        raise InputError("The received source package contains duplicate or too many entries.")
    if not {MANIFEST_NAME, "edit.edl", "shots.csv"} <= names:
        raise InputError("The package omits the cut list, EDL or shot sheet.")
    if any(item.filename.startswith("/") or ".." in PurePosixPath(item.filename).parts or item.is_dir() for item in items):
        raise InputError("The package has an unsupported entry path.")
    if sum(item.file_size for item in items) > 80 * 1024**2 or root.getinfo(MANIFEST_NAME).file_size > 1 * 1024**2:
        raise InputError("The expanded source package exceeds its inspection budget.")
    return mapping(json.loads(root.read(MANIFEST_NAME)), "Delivered source manifest"), names


def _verify_spans(manifest, sources):
    rows = sequence(manifest.get("timeline"), "Delivered shot spans", 1, MAX_CUTS)
    cumulative = 0
    claimed_ids = set()
    for i, raw in enumerate(rows, 1):
        row = mapping(raw, "Delivered span")
        ids = sequence(row.get("capture_ids"), "Delivered picture frames", 1, MAX_EDIT_FRAMES)
        hashes = sequence(row.get("frame_hashes"), "Delivered frame fingerprints", len(ids), len(ids))
        first = row.get("first")
        if type(first) is not int or first < 0:
            raise InputError("A delivered source frame address is malformed.")
        if row.get("edit_index") != i or row.get("record_in") != cumulative or row.get("record_out_exclusive") != cumulative + len(ids):
            raise InputError("The delivered source spans do not form a continuous ordered edit.")
        for n, (key, digest) in enumerate(zip(ids, hashes, strict=True)):
            source = sources.get(key) if isinstance(key, str) else None
            if not isinstance(source, dict) or source.get("capture_hash") != digest or source.get("slate") != row.get("slate") or source.get("frame") != first + n:
                raise InputError("A delivered original is not the frame cited by the cut list.")
            claimed_ids.add(key)
        cumulative += len(ids)
    if cumulative > MAX_EDIT_FRAMES or claimed_ids != set(sources):
        raise InputError("The delivery omits a cited frame or contains unrelated frames.")
    return rows, cumulative


def inspect_package(data):
    if not data or len(data) > MAX_PACKAGE_BYTES:
        raise InputError("Choose a nonempty source package no larger than 25 MiB.")
    try:
        with ZipFile(BytesIO(data)) as root:
            manifest, names = _package_document(root)
            if manifest.get("schema") != EDIT_FORMAT:
                raise InputError("The delivered archive is not a CutLedger edit package.")
            rate = Rate.parse(manifest.get("rate"))
            sources = mapping(manifest.get("source_evidence"), "Delivered frame evidence")
            rows, count = _verify_spans(manifest, sources)
            if manifest.get("fingerprint") != _sha(_bytes({"rate": rate.name, "timeline": rows})):
                raise InputError("The cut list fingerprint changed inside the delivery.")
            expected_members = {MANIFEST_NAME, "edit.edl", "shots.csv"}
            for key, raw in sources.items():
                obj = mapping(raw, "Delivered frame evidence")
                for role, suffix in (("original", "source"), ("support", "mask")):
                    path = f"frames/{key}.{suffix}"
                    if obj.get(role) != path or path not in names or _sha(root.read(path)) != obj.get(f"{role}_sha256"):
                        raise InputError("An original frame or its support does not match its delivery fingerprint.")
                    expected_members.add(path)
            if names != expected_members:
                raise InputError("The package contains unused material.")
            paper = manifest | {"timeline": rows}
            if edl_text(paper) != root.read("edit.edl") or shot_csv(paper) != root.read("shots.csv"):
                raise InputError("The EDL or shot sheet disagrees with the verified cut list.")
    except (BadZipFile, UnicodeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        if isinstance(exc, InputError):
            raise
        raise InputError("The delivered source manifest or ZIP could not be decoded.") from exc
    return {"valid": True, "frame_count": count, "unique_originals": len(sources),
            "rate": rate.name, "title": manifest["title"], "fingerprint": manifest["fingerprint"], "clips": len(rows)}


def edit_contact(store, workspace, edit):
    keys = list(dict.fromkeys(key for clip in edit["timeline"] for key in (clip["capture_ids"][0], clip["capture_ids"][-1])))
    return contact_sheet(source_list(store, workspace, keys))
