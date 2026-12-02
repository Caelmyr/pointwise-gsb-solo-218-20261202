"""Original-frame evidence for the continuity editor."""

from collections import defaultdict
from io import BytesIO
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import find_objects, label

from .colour import rgb_lab
from .film_store import native_point, witness_evidence
from .film_time import Rate
from .values import InputError, integer, mapping, sequence, text_value, value_range


TOOLS = {
    "staging": ("Screen direction", 1, 1),
    "compare": ("Compare source frames", 2, 2),
    "motion": ("Subject trajectory", 1, 24),
    "action": ("Action and prop continuity", 2, 2),
    "patch": ("Matched colour patches", 2, 2),
    "scopes": ("Exposure scopes", 1, 1),
    "matte": ("Frame coverage and safe area", 1, 1),
    "marker": ("Locate a coloured marker", 1, 1),
    "contact": ("Source contact sheet", 1, 24),
}
_TOOL_KEYS = tuple(TOOLS)


def tool_list():
    return [{"id": key, "title": title, "minimum": lo, "maximum": hi} for key, (title, lo, hi) in TOOLS.items()]


def source_list(store, workspace, keys):
    if len(set(keys)) != len(keys):
        raise InputError("Choose each source frame once in a screening.")
    sources = []
    for key in keys:
        take, ordinal, capture, frame = store.film_frame(key, workspace)
        rate = Rate.parse(take["rate"])
        witnesses = store.witnesses(key, frame)
        serial = [{k: row[k] for k in ("id", "version", "kind", "label", "point", "note")}
                  | ({"target": row["target"]} if "target" in row else {}) for row in witnesses]
        identity = {"capture_id": key, "hash": capture.frame_hash, "take_id": take["id"], "slate": take["slate"],
                    "frame": ordinal, "timecode": rate.timecode(take["source_start"] + ordinal), "rate": rate.name,
                    "width": frame.shape[1], "height": frame.shape[0], "witnesses": serial}
        sources.append((identity, frame, witnesses))
    return sources


def frozen_sources(store, workspace, old):
    sources = []
    for identity in old:
        take, index, capture, frame = store.film_frame(identity["capture_id"], workspace)
        if capture.frame_hash != identity["hash"] or take["id"] != identity["take_id"] or index != identity["frame"]:
            raise InputError("A saved analysis no longer refers to the same source frame.")
        witnesses = [item | witness_evidence(item, frame) for item in identity["witnesses"]]
        sources.append((identity, frame, witnesses))
    return sources


def _exclusive(items, kind):
    groups = defaultdict(list)
    for item in items:
        if item["kind"] == kind:
            groups[item["label"]].append(item)
    return groups


def _one(group):
    if len(group) == 1 and group[0]["usable"]:
        return group[0]
    return None


def _screen_vector(item, margin):
    if not item["usable"]:
        return None
    xx = item["target"][0] - item["point"][0]
    if xx >= margin:
        return "right"
    if xx <= -margin:
        return "left"
    return "neutral"


def staging(sources, params):
    _, frame, evidence = sources[0]
    margin = integer(params.get("margin", 4), "Horizontal decision margin", 1, 50)
    actors = []
    for name, group in sorted(_exclusive(evidence, "actor").items()):
        chosen = _one(group)
        actors.append({"actor": name, "position": chosen["point"] if chosen else None,
                       "evidence": "read" if chosen else "ambiguous" if len(group) > 1 else "outside support"})
    ordered = sorted((row for row in actors if row["position"] is not None), key=lambda row: row["position"][0])
    order = [row["actor"] for row in ordered]
    ambiguous_order = any(b["position"][0] - a["position"][0] < margin for a, b in zip(ordered, ordered[1:]))
    looks = []
    for name, group in sorted(_exclusive(evidence, "eyeline").items()):
        chosen = _one(group)
        looks.append({"actor": name, "direction": _screen_vector(chosen, margin) if chosen else None,
                      "origin": chosen["point"] if chosen else None, "target": chosen["target"] if chosen else None})
    return {"actors": actors, "screen_order": None if ambiguous_order else order,
            "eyelines": looks, "margin_px": margin, "image_width": frame.shape[1]}


def _read_label(value):
    return text_value(value, "Witness label", 60)


def _normalized(point, shape):
    height, width = shape
    return [round(point[0] / (width - 1), 6), round(point[1] / (height - 1), 6)]


def compare(sources, params):
    first, second = sources
    a = staging([first], params)
    b = staging([second], params)
    left = {row["actor"]: row for row in a["actors"]}
    right = {row["actor"]: row for row in b["actors"]}
    labels = sorted(set(left) | set(right))
    locations = []
    for name in labels:
        p = left.get(name, {}).get("position")
        q = right.get(name, {}).get("position")
        relative = None
        if p is not None and q is not None:
            relative = [round(x - y, 6) for x, y in zip(_normalized(q, second[1].shape), _normalized(p, first[1].shape))]
        locations.append({"actor": name, "outgoing_xy": p, "incoming_xy": q, "screen_displacement": relative})
    both_have_same_cast = len(a["actors"]) >= 2 and len(a["actors"]) == len(b["actors"]) and set(left) == set(right)
    ordering = "insufficient witnesses"
    if both_have_same_cast and all(row["screen_displacement"] is not None for row in locations):
        if a["screen_order"] is not None and b["screen_order"] is not None:
            ordering = "same screen order" if a["screen_order"] == b["screen_order"] else "screen order reversed"
    return {"first": a, "second": b, "compared_actors": locations, "observed_order": ordering}


def motion(sources, params):
    label_text = _read_label(params.get("label", "Mira"))
    kind = params.get("kind", "actor")
    if kind not in {"actor", "gesture", "prop", "landmark"}:
        raise InputError("Select an actor, gesture, prop or landmark for a trajectory.")
    if len({source[0]["take_id"] for source in sources}) != 1:
        raise InputError("A native trajectory must be contained in one take.")
    sources = sorted(sources, key=lambda record: record[0]["frame"])
    rows = []
    speed = []
    distance = 0.0
    prev = None
    for basis, frame, evidence in sources:
        row = {"timecode": basis["timecode"], "frame": basis["frame"], "capture_id": basis["capture_id"], "point": None,
               "segment_px": None, "speed_px_sec": None}
        chosen = _one(_exclusive(evidence, kind).get(label_text, []))
        if chosen is not None:
            row["point"] = chosen["point"]
            px_gap = min(row["point"][0], frame.shape[1] - 1 - row["point"][0])
            row["edge_distance_px"] = px_gap
            if prev is not None and row["frame"] == prev["frame"] + 1:
                segment = math.dist(row["point"], prev["point"])
                rate = Rate.parse(basis["rate"])
                sample_speed = segment / float(rate.timebase)
                row["segment_px"] = round(segment, 4)
                row["speed_px_sec"] = round(sample_speed, 4)
                speed.append(sample_speed)
                distance += segment
        prev = row if chosen is not None else None
        rows.append(row)
    return {"label": label_text, "kind": kind, "samples": rows, "supported_frames": sum(row["point"] is not None for row in rows),
            "measured_path_px": round(distance, 4), "peak_speed_px_sec": round(max(speed), 4) if speed else None}


def action(sources, params):
    raw = params.get("kinds", ["gesture", "prop", "effect"])
    kinds = sequence(raw, "Action witness classes", 1, 3)
    if any(kind not in {"gesture", "prop", "effect"} for kind in kinds):
        raise InputError("Action comparison reads gestures, props and physical effects.")
    comparisons = []
    tally = defaultdict(int)
    for kind in dict.fromkeys(kinds):
        a = _exclusive(sources[0][2], kind)
        b = _exclusive(sources[1][2], kind)
        for name in sorted(set(a) | set(b)):
            out, into = _one(a.get(name, [])), _one(b.get(name, []))
            state = "missing evidence"
            if out is not None and into is not None:
                n1, n2 = out["note"].strip(), into["note"].strip()
                state = "unlabeled" if not n1 or not n2 else "same state" if n1 == n2 else "state changed"
            tally[state] += 1
            comparisons.append({"label": name, "kind": kind,
                "outgoing": None if out is None else {"state": out["note"], "read": out["point_read"]},
                "incoming": None if into is None else {"state": into["note"], "read": into["point_read"]}, "status": state})
    return {"compared": comparisons, "counts": dict(tally)}


def _rect(frame, inputs):
    height, width = frame.shape
    coords = sequence(inputs, "Original rectangle", 4, 4)
    left = integer(coords[0], "Left", 0, width - 1)
    top = integer(coords[1], "Top", 0, height - 1)
    right = integer(coords[2], "Right", left, width - 1)
    bottom = integer(coords[3], "Bottom", top, height - 1)
    return left, top, right, bottom


def _default_patch(frame):
    height, width = frame.shape
    return [max(0, width // 2 - 12), max(0, height // 2 - 12), min(width - 1, width // 2 + 12), min(height - 1, height // 2 + 12)]


def _colour_patch(frame, selected):
    left, top, right, bottom = selected
    valid = frame.valid[top:bottom + 1, left:right + 1]
    rgb = frame.rgb[top:bottom + 1, left:right + 1][valid]
    info = {"rect": list(selected), "supported": int(valid.sum()), "total": int(valid.size), "median_lab": None, "median_rgb": None,
            "clipped_black": None, "clipped_white": None}
    if rgb.size:
        lab = rgb_lab(rgb.reshape(1, -1, 3))[0]
        info["median_lab"] = np.median(lab, axis=0).round(5).tolist()
        info["median_rgb"] = np.median(rgb, axis=0).tolist()
        info["clipped_black"] = int(np.count_nonzero(np.all(rgb == 0, axis=1)))
        info["clipped_white"] = int(np.count_nonzero(np.any(rgb == 255, axis=1)))
    return info


def patch(sources, params):
    values = []
    for name, source in zip(("first", "second"), sources, strict=True):
        frame = source[1]
        values.append(_colour_patch(frame, _rect(frame, params.get(name, _default_patch(frame)))))
    a, b = values
    difference = math.dist(a["median_lab"], b["median_lab"]) if a["supported"] and b["supported"] else None
    return {"first": a, "second": b, "median_cie76": round(difference, 5) if difference is not None else None,
            "fully_supported": all(item["supported"] == item["total"] for item in values)}


def _legal_range(params):
    limits = sequence(params.get("legal", [16, 235]), "Code range", 2, 2)
    return integer(limits[0], "Low", 0, 254), integer(limits[1], "High", int(limits[0]) + 1, 255)


def scopes(sources, params):
    _, frame, _ = sources[0]
    low, high = _legal_range(params)
    stride = integer(params.get("column_bins", 32), "Waveform bands", 4, 64)
    rgb = frame.rgb[frame.valid]
    light = np.rint(frame.rgb.astype(np.float32) @ np.array([.2126, .7152, .0722])).astype(np.uint8)
    waveform = []
    for slab in np.array_split(np.arange(frame.shape[1]), min(stride, frame.shape[1])):
        validity = frame.valid[:, slab]
        seen_light = light[:, slab][validity]
        if seen_light.size == 0:
            waveform.append({"left": int(slab[0]), "right": int(slab[-1]), "count": 0, "codes": []})
        else:
            bins = np.bincount(seen_light // 4, minlength=64)
            waveform.append({"left": int(slab[0]), "right": int(slab[-1]), "count": int(seen_light.size), "codes": bins.tolist()})
    histograms = [np.bincount(rgb[:, channel] // 4, minlength=64).tolist() for channel in range(3)]
    return {"histograms": histograms, "waveform": waveform, "supported": int(rgb.shape[0]), "legal": [low, high],
            "below_range": int(np.count_nonzero(np.any(rgb < low, axis=1))),
            "above_range": int(np.count_nonzero(np.any(rgb > high, axis=1))), "bins": 64}


def matte(sources, params):
    _, frame, evidence = sources[0]
    height, width = frame.shape
    percent = value_range(params.get("inset_pct", 10), "Picture-safe inset", 0, 35)
    inset_x, inset_y = math.ceil(width * percent / 100), math.ceil(height * percent / 100)
    safe = np.zeros(frame.shape, bool)
    safe[inset_y:height - inset_y, inset_x:width - inset_x] = True
    counts = {"total_supported": int(frame.valid.sum()), "total_pixels": int(frame.valid.size), "safe_supported": int((safe & frame.valid).sum()),
              "safe_pixels": int(safe.sum())}
    marks = []
    for item in evidence:
        point = item["point_read"]
        x, y = point["xy"]
        marks.append({"label": item["label"], "kind": item["kind"], "point": [x, y],
                      "position": None if not point["supported"] else "inside" if safe[y, x] else "cropped"})
    return {"safe_rect": [inset_x, inset_y, width - inset_x - 1, height - inset_y - 1], "counts": counts, "marks": marks}


def marker(sources, params):
    _, frame, _ = sources[0]
    sample = sequence(params.get("sample"), "Reference marker RGB", 3, 3)
    ref = np.asarray([integer(code, "Marker channel", 0, 255) for code in sample], np.int16)
    tolerance = integer(params.get("tolerance", 15), "Channel tolerance", 1, 80)
    minimum = integer(params.get("minimum", 9), "Minimum connected marker size", 1, 10000)
    near = np.max(np.abs(frame.rgb.astype(np.int16) - ref[None, None, :]), axis=2) <= tolerance
    tagged, _ = label(near & frame.valid)
    boxes = find_objects(tagged)
    candidates = []
    for i, (ys, xs) in enumerate(boxes, 1):
        yy, xx = np.nonzero(tagged[ys, xs] == i)
        if len(xx) < minimum:
            continue
        cx, cy = float(xs.start + xx.mean()), float(ys.start + yy.mean())
        selected = int(np.argmin((xx + xs.start - cx) ** 2 + (yy + ys.start - cy) ** 2))
        anchor = [int(xs.start + xx[selected]), int(ys.start + yy[selected])]
        candidates.append({"box": [xs.start, ys.start, xs.stop - 1, ys.stop - 1], "pixels": int(len(xx)),
                           "centre": [round(cx, 3), round(cy, 3)], "anchor": native_point(frame, anchor)})
    candidates.sort(key=lambda item: (-item["pixels"], item["box"]))
    return {"reference": ref.tolist(), "tolerance": tolerance, "candidate_count": len(candidates), "markers": candidates[:40]}


def contact(sources, params):
    counts = []
    for source, frame, evidence in sources:
        counts.append({"timecode": source["timecode"], "take": source["slate"], "capture_id": source["capture_id"],
                       "native_coverage": round(float(frame.valid.mean()), 5), "supported_witnesses": sum(item["usable"] for item in evidence)})
    return {"frames": counts, "sheet_rows": math.ceil(len(counts) / 4)}


_HANDLERS = dict(zip(_TOOL_KEYS, (staging, compare, motion, action, patch, scopes, matte, marker, contact), strict=True))


def execute(store, workspace, operation, keys, raw_options):
    if operation not in TOOLS:
        raise InputError("Choose a supported continuity screening operation.")
    lo, hi = TOOLS[operation][1:]
    capture_ids = sequence(keys, "Source frames", lo, hi)
    options = mapping(raw_options, "Screening settings")
    sources = source_list(store, workspace, capture_ids)
    basis = {"sources": [item[0] for item in sources], "options": options}
    return basis, _HANDLERS[operation](sources, options)


def reproduce(store, workspace, saved):
    basis = saved["basis"]
    sources = frozen_sources(store, workspace, basis["sources"])
    answer = _HANDLERS[saved["operation"]](sources, basis["options"])
    return {"match": answer == saved["result"], "result": answer, "screening_id": saved["id"]}


def _view(frame, size):
    photo = frame.rgb.copy()
    yy, xx = np.indices(frame.shape)
    check = (xx // 8 + yy // 8) % 2
    shades = np.where(check, 25, 49).astype(np.uint8)
    photo[~frame.valid] = np.repeat(shades[:, :, None], 3, axis=2)[~frame.valid]
    image = Image.fromarray(photo)
    image.thumbnail(size, Image.Resampling.LANCZOS)
    return image


def contact_sheet(sources):
    columns = min(4, len(sources))
    rows = math.ceil(len(sources) / columns)
    page = Image.new("RGB", (24 + columns * 244, 61 + rows * 166), (22, 27, 35))
    draw = ImageDraw.Draw(page)
    heading = ImageFont.load_default(size=20)
    ordinary = ImageFont.load_default(size=13)
    draw.text((14, 13), "CUTLEDGER  /  SOURCE CONTACT SHEET", font=heading, fill=(241, 242, 231))
    for n, (source, frame, _) in enumerate(sources):
        row, column = divmod(n, columns)
        x, y = 13 + column * 244, 54 + row * 166
        draw.rectangle((x, y, x + 231, y + 127), fill=(13, 16, 22))
        thumbnail = _view(frame, (232, 128))
        page.paste(thumbnail, (x + (232 - thumbnail.width) // 2, y + (128 - thumbnail.height) // 2))
        draw.text((x, y + 134), f'{source["slate"]}  ·  {source["timecode"]}', fill=(219, 218, 211), font=ordinary)
        coverage = 100 * float(frame.valid.mean())
        draw.text((x, y + 150), f'{coverage:.2f}% native support  |  {frame.shape[1]}×{frame.shape[0]}', fill=(149, 159, 174), font=ordinary)
    output = BytesIO()
    page.save(output, "PNG")
    return output.getvalue()


def annotated_sheet(sources):
    images = []
    for basis, frame, witnesses in sources:
        photograph = _view(frame, (570, 335))
        sx = photograph.width / frame.shape[1]
        sy = photograph.height / frame.shape[0]
        canvas = ImageDraw.Draw(photograph)
        for item in witnesses:
            x, y = item["point"]
            x, y = (x + .5) * sx, (y + .5) * sy
            tone = (255, 188, 130) if item["usable"] else (255, 116, 115)
            if item.get("target") and item["usable"]:
                tx, ty = item["target"]
                canvas.line((x, y, (tx + .5) * sx, (ty + .5) * sy), fill=(128, 212, 218), width=2)
            canvas.ellipse((x-4, y-4, x+4, y+4), outline=tone, width=2)
        images.append((basis, photograph, witnesses))
    width = 20 + len(images) * 590
    height = 102 + max(photo.height + 20 * len(witnesses) for _, photo, witnesses in images)
    output = Image.new("RGB", (width, height), (23, 28, 35))
    canvas = ImageDraw.Draw(output)
    thick = ImageFont.load_default(size=19)
    regular = ImageFont.load_default(size=13)
    canvas.text((17, 12), "CUTLEDGER  /  FRAME WITNESS SHEET", font=thick, fill=(238, 239, 234))
    for column, (source, photo, witnesses) in enumerate(images):
        left = 16 + column * 590
        canvas.text((left, 46), f'{source["slate"]} · {source["timecode"]}', font=regular, fill=(239, 180, 128))
        output.paste(photo, (left, 68))
        for row, item in enumerate(witnesses):
            colour = (217, 224, 232) if item["usable"] else (247, 145, 143)
            site = tuple(item["point"])
            status = "source-supported" if item["usable"] else "no observed support"
            canvas.text((left, 78 + photo.height + row * 20), f'{item["label"]} · {item["kind"]} · {site} · {status}', font=regular, fill=colour)
    packed = BytesIO()
    output.save(packed, "PNG")
    return packed.getvalue()
