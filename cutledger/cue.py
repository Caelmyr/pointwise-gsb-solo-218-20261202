"""Cue-card evidence, subtitle scheduling and returned-VTT verification.

A physical raise is accepted only when the same locked cut frame supports all
three clapper sites for a performer:

* the wardrobe label has the performer's label colour,
* the board-number block has the colour registered for this board number,
* the board-state block shows the raised colour.

A different board number or the lowered state colour is a mismatch. A site that
the source mask does not measure is an unfilmed origin: the raise stays
undetermined and is never inferred from timing or from matching card text.

Scheduling is built from the observed raise frames, never from the field sheet
alone. One real raise event may sign at most one subtitle block, each printed
cut frame carries at most one block, and minimum reading length uses
continuous cut frames measured from the cut start.
"""

from dataclasses import dataclass
import re

from .film_time import Rate
from .values import InputError, integer, mapping, sequence, text_value


CUE_SCHEMA = "cutledger.cue-lock.v1"
VTT_NAME = "subtitles.vtt"
MAX_EVENTS = 24
MAX_PERFORMERS = 8
MAX_BLOCKS = 24
RAISED = "raised"
LOWERED = "lowered"
MISSING = "origin-missing"
MISMATCH = "mismatch"
SINGLE = "single"
JOINT = "joint"
# Exercise stills are lossless PNGs with solid painted blocks; an exact read is
# the supported claim. A small channel tolerance still rejects the lowered
# slate colour (77/83/89) and every other registered patch.
COLOUR_TOLERANCE = 2


def _rgb(value, label):
    items = sequence(value, label, 3, 3)
    return [integer(channel, label, 0, 255) for channel in items]


def _xy(value, shape, label):
    items = sequence(value, label, 2, 2)
    x = integer(items[0], f"{label} x", 0, shape[1] - 1)
    y = integer(items[1], f"{label} y", 0, shape[0] - 1)
    return [x, y]


def _same_colour(actual, expected):
    return actual is not None and all(abs(int(a) - int(b)) <= COLOUR_TOLERANCE for a, b in zip(actual, expected))


def _read(frame, xy):
    x, y = xy
    if not bool(frame.valid[y, x]):
        return None
    return [int(v) for v in frame.rgb[y, x]]


@dataclass(frozen=True)
class Site:
    role: str
    xy: tuple
    expected: tuple

    def evaluate(self, frame):
        actual = _read(frame, self.xy)
        if actual is None:
            return {"role": self.role, "xy": list(self.xy), "expected_rgb": list(self.expected),
                    "actual_rgb": None, "supported": False, "matches": False}
        matches = _same_colour(actual, self.expected)
        return {"role": self.role, "xy": list(self.xy), "expected_rgb": list(self.expected),
                "actual_rgb": actual, "supported": True, "matches": matches}


def _performer_spec(raw, shape, raised_rgb, lowered_rgb):
    item = mapping(raw, "Performer cue sheet")
    name = text_value(item.get("actor"), "Actor name", 60)
    label_rgb = _rgb(item.get("label_rgb"), "Wardrobe label colour")
    number_rgb = _rgb(item.get("number_rgb"), "Board-number block colour")
    sites = (
        Site("wardrobe-label", tuple(_xy(item.get("label_xy"), shape, "Wardrobe label point")), tuple(label_rgb)),
        Site("board-number", tuple(_xy(item.get("number_xy"), shape, "Board-number block point")), tuple(number_rgb)),
        Site("board-state", tuple(_xy(item.get("state_xy"), shape, "Board-state block point")), tuple(raised_rgb)),
    )
    lowered = tuple(_rgb(item.get("lowered_rgb", lowered_rgb), "Lowered state colour"))
    return {"name": name, "sites": sites, "raised_rgb": tuple(raised_rgb), "lowered_rgb": lowered}


def _event_spec(raw, performers, frame_count):
    item = mapping(raw, "Logged cue raise")
    actor = text_value(item.get("actor"), "Raise actor", 60)
    if actor not in performers:
        raise InputError(f"Raise event for {actor} has no performer cue sheet.")
    board_number = text_value(item.get("board_number"), "Board number", 24)
    board_word = text_value(item.get("board_word"), "Board word", 120)
    first = integer(item.get("first_frame"), "Raise first cut frame", 0, frame_count - 1)
    last = integer(item.get("last_frame"), "Raise last cut frame", first, frame_count - 1)
    key = (actor, board_number, board_word, first, last)
    return {"actor": actor, "board_number": board_number, "board_word": board_word,
            "first_frame": first, "last_frame": last, "key": key}


def parse_sheet(payload, shape, frame_count):
    body = mapping(payload, "Cue field sheet")
    raised_rgb = tuple(_rgb(body.get("raised_rgb"), "Raised state colour"))
    lowered_rgb = tuple(_rgb(body.get("lowered_rgb"), "Lowered state colour"))
    performer_rows = sequence(body.get("performers"), "Performer cue sheets", 1, MAX_PERFORMERS)
    performers = {}
    for raw in performer_rows:
        spec = _performer_spec(raw, shape, raised_rgb, lowered_rgb)
        if spec["name"] in performers:
            raise InputError(f"Duplicate performer sheet for {spec['name']}.")
        performers[spec["name"]] = spec
    events = []
    seen = set()
    for raw in sequence(body.get("events"), "Logged raises", 1, MAX_EVENTS):
        event = _event_spec(raw, performers, frame_count)
        if event["key"] in seen:
            raise InputError("The same raise is logged twice; split repeated physical events.")
        seen.add(event["key"])
        events.append(event)
    return performers, events


def _frame_verdict(frame, performer):
    sites = [site.evaluate(frame) for site in performer["sites"]]
    supported = all(site["supported"] for site in sites)
    if not supported:
        state = MISSING
    elif all(site["matches"] for site in sites):
        state = RAISED
    else:
        state = MISMATCH
    return {"state": state, "sites": sites,
            "lowered_seen": supported and _same_colour(_read(frame, performer["sites"][2].xy), performer["lowered_rgb"])}


def evaluate_events(load_cut_frame, frame_count, performers, events):
    """Read real locked cut frames for every logged raise.

    Returns one row per physical event with its observed raise frames, plus a
    per-frame three-site verdict so a reopened lock can show the exact source
    behind every subtitle signature.
    """
    rows = []
    for event in events:
        performer = performers[event["actor"]]
        frames = []
        observed = []
        missing = []
        mismatch = []
        for cut_index in range(event["first_frame"], event["last_frame"] + 1):
            verdict = _frame_verdict(load_cut_frame(cut_index), performer)
            frames.append({"cut_frame": cut_index, **verdict})
            if verdict["state"] == RAISED:
                observed.append(cut_index)
            elif verdict["state"] == MISSING:
                missing.append(cut_index)
            else:
                mismatch.append(cut_index)
        rows.append({**{k: v for k, v in event.items() if k != "key"}, "event_key": list(event["key"]),
                     "observed_frames": observed, "missing_origin_frames": missing,
                     "mismatch_frames": mismatch, "determined": bool(observed or mismatch),
                     "frame_checks": frames})
    return rows


def _runs(indices):
    if not indices:
        return []
    runs = []
    start = previous = indices[0]
    for value in indices[1:]:
        if value == previous + 1:
            previous = value
            continue
        runs.append((start, previous))
        start = previous = value
    runs.append((start, previous))
    return runs


def _signature(event):
    return f'{event["actor"]} #{event["board_number"]}'


def cue_text(event):
    return f'{_signature(event)}: {event["board_word"]}'


def joint_text(events):
    signatures = " + ".join(_signature(event) for event in events)
    words = {event["board_word"] for event in events}
    if len(words) != 1:
        raise InputError("A joint subtitle needs the same board word from every performer.")
    return f'{signatures}: {next(iter(words))}'


def _event_lookup(evidence):
    lookup = {}
    for row in evidence:
        lookup[(row["actor"], row["board_number"], row["board_word"])] = row
    return lookup


def _validate_blocks(blocks, evidence, frame_count, minimum):
    """Shared gate used by both candidate schedules and returned VTT files."""
    lookup = _event_lookup(evidence)
    used = set()
    occupied = {}
    clean = []
    for raw in blocks:
        block = mapping(raw, "Subtitle block")
        first = integer(block.get("first_frame"), "Subtitle first frame", 0, frame_count - 1)
        last = integer(block.get("last_frame"), "Subtitle end frame", first, frame_count - 1)
        if last - first + 1 < minimum:
            raise InputError(f"Block on cut frames {first}-{last} is shorter than the minimum reading length.")
        refs = sequence(block.get("events"), "Subtitle signatures", 1, MAX_PERFORMERS)
        resolved = []
        for ref in refs:
            identity = mapping(ref, "Subtitle signature")
            key = (text_value(identity.get("actor"), "Signature actor", 60),
                   text_value(identity.get("board_number"), "Signature board number", 24),
                   text_value(identity.get("board_word"), "Signature board word", 120))
            event = lookup.get(key)
            if event is None:
                raise InputError(f"A subtitle credits {key[0]} #{key[1]} without a supported raise event.")
            if key in used:
                raise InputError(f'{key[0]} #{key[1]} "{key[2]}" signs more than one subtitle block.')
            used.add(key)
            resolved.append(event)
        words = {event["board_word"] for event in resolved}
        if len(words) != 1:
            raise InputError("One subtitle block can carry only one board word.")
        for cut_index in range(first, last + 1):
            if cut_index in occupied:
                raise InputError(f"Cut frame {cut_index} would carry two subtitle blocks.")
            occupied[cut_index] = True
            for event in resolved:
                if cut_index not in event["observed_frames"]:
                    reason = "its origin is not filmed there" if cut_index in event["missing_origin_frames"] else "the raise is not observed there"
                    raise InputError(f'{event["actor"]} #{event["board_number"]} cannot sign cut frame {cut_index}: {reason}.')
        clean.append({"first_frame": first, "last_frame": last, "events": resolved,
                      "mode": JOINT if len(resolved) > 1 else SINGLE,
                      "text": joint_text(resolved) if len(resolved) > 1 else cue_text(resolved[0])})
    clean.sort(key=lambda item: (item["first_frame"], item["last_frame"]))
    return clean


def _single_candidates(evidence, minimum):
    candidates = []
    for event in evidence:
        for start, end in _runs(event["observed_frames"]):
            # Every continuous observed window that reaches the reading minimum
            # is a legal placement; the picker resolves overlaps between events.
            for first in range(start, end + 1):
                for last in range(max(first, first + minimum - 1), end + 1):
                    candidates.append({"first_frame": first, "last_frame": last, "events": [event],
                                       "mode": SINGLE, "text": cue_text(event)})
    return candidates


def _joint_candidates(evidence, minimum):
    groups = {}
    for event in evidence:
        for word_run in _runs(event["observed_frames"]):
            groups.setdefault(event["board_word"], []).append((event, word_run))
    candidates = []
    for word, members in groups.items():
        if len(members) < 2:
            continue
        # A joint block needs every performer visibly holding the same word for
        # the whole interval; intersect the observed continuous runs directly.
        for i, (event_a, run_a) in enumerate(members):
            for event_b, run_b in members[i + 1:]:
                if event_a["actor"] == event_b["actor"]:
                    continue
                first = max(run_a[0], run_b[0])
                last = min(run_a[1], run_b[1])
                if last - first + 1 >= minimum:
                    candidates.append({"first_frame": first, "last_frame": last,
                                       "events": [event_a, event_b], "mode": JOINT,
                                       "text": joint_text([event_a, event_b])})
    return candidates


def build_schedules(evidence, frame_count, minimum):
    """Compare the two genuinely issuable schedules on one subtitle track."""
    determined = [row for row in evidence if row["determined"]]
    undetermined = [row for row in evidence if not row["determined"]]

    # Option A: preserve each raise's single-person signature, in observed order.
    single = _place_single(determined, frame_count, minimum)
    single_report = _schedule_report(SINGLE, single, determined, undetermined)

    # Option B: place every actually-observed joint window first, then cover the
    # remaining raises with single blocks. A joint block is never back-formed
    # from two single windows: it exists only on directly observed overlap.
    joint = _place_joint(determined, frame_count, minimum)
    joint_report = _schedule_report(JOINT, joint, determined, undetermined)
    return single_report, joint_report


def _available(first, last, occupied):
    return not any(occupied[index] for index in range(first, last + 1))


def _place_single(events, frame_count, minimum):
    # Backtracking interval selection covering every observed raise. The
    # objective maximises total scheduled frames; the tie-break keeps earlier
    # observed raises first, matching the required on-screen order.
    solution = _backtrack(events, [False] * frame_count, minimum)
    if solution is None:
        # Not every raise can be issued; fall back to a best-effort greedy set.
        return _commit(sorted(_single_candidates(events, minimum),
                              key=lambda item: (item["last_frame"] - item["first_frame"], item["first_frame"])),
                       events, frame_count, minimum)
    solution.sort(key=lambda item: item["first_frame"])
    return _validate_blocks(solution, events, frame_count, minimum)


def _backtrack(events, occupied, minimum, fixed_blocks=None):
    by_event = {tuple(event["event_key"]): _single_candidates([event], minimum) for event in events}
    starts = {tuple(event["event_key"]): event["observed_frames"][0] for event in events}
    ordered_events = sorted(by_event, key=lambda key: (starts[key], key))
    event_rank = {key: rank for rank, key in enumerate(ordered_events)}
    best = {"blocks": None, "score": (-1, None)}
    chosen = list(fixed_blocks or [])
    used_fixed = {identity for block in chosen for identity in
                  (tuple(row["event_key"]) for row in block["events"])}
    # Most constrained event first (fewest legal windows) keeps the search
    # complete; the score tie-break below restores observed raise ordering.
    pending = sorted((key for key in ordered_events if key not in used_fixed),
                     key=lambda key: (len(by_event[key]), starts[key], key))

    def score(blocks):
        total = sum(block["last_frame"] - block["first_frame"] + 1 for block in blocks)
        # Tie-break in observed raise order: among equal totals, honour the
        # earlier observed raise first - its block should start as early as the
        # frames allow, then hold as long as possible; later raises follow.
        window_for = {}
        for block in blocks:
            for row in block["events"]:
                window_for[event_rank[tuple(row["event_key"])]] = (
                    block["first_frame"],
                    -(block["last_frame"] - block["first_frame"] + 1),
                )
        order = tuple(window_for[rank] for rank in range(len(ordered_events)))
        return total, order

    def search(position):
        if position == len(pending):
            current = score(chosen)
            if best["score"][1] is None or current > best["score"]:
                best["score"] = current
                best["blocks"] = [dict(block) for block in chosen]
            return
        key = pending[position]
        windows = sorted(by_event[key], key=lambda item: (-(item["last_frame"] - item["first_frame"]),
                                                          item["first_frame"]))
        for candidate in windows:
            if not _available(candidate["first_frame"], candidate["last_frame"], occupied):
                continue
            for index in range(candidate["first_frame"], candidate["last_frame"] + 1):
                occupied[index] = True
            chosen.append(candidate)
            search(position + 1)
            chosen.pop()
            for index in range(candidate["first_frame"], candidate["last_frame"] + 1):
                occupied[index] = False

    search(0)
    return best["blocks"]


def _place_joint(events, frame_count, minimum):
    # All directly observed joint windows are placed first; remaining raises
    # are then covered with the same backtracking single-signature search.
    joint_candidates = sorted(_joint_candidates(events, minimum),
                              key=lambda item: (item["first_frame"], -(item["last_frame"] - item["first_frame"])))
    occupied = [False] * frame_count
    placed = []
    used = set()
    for candidate in joint_candidates:
        identities = {tuple(row["event_key"]) for row in candidate["events"]}
        if identities & used or not _available(candidate["first_frame"], candidate["last_frame"], occupied):
            continue
        placed.append({**candidate})
        used |= identities
        for index in range(candidate["first_frame"], candidate["last_frame"] + 1):
            occupied[index] = True
    remaining = [event for event in events if tuple(event["event_key"]) not in used]
    if remaining:
        singles = _backtrack(remaining, occupied, minimum, fixed_blocks=placed)
        if singles is None:
            # Joint blocks made full coverage impossible; report as not issuable.
            return _validate_blocks(placed, events, frame_count, minimum)
        placed = singles
    placed.sort(key=lambda item: item["first_frame"])
    return _validate_blocks(placed, events, frame_count, minimum)


def _commit(ordered, events, frame_count, minimum):
    placed = []
    used_events = set()
    occupied = [False] * frame_count
    for candidate in ordered:
        identities = {tuple(row["event_key"]) for row in candidate["events"]}
        if identities & used_events:
            continue
        if not _available(candidate["first_frame"], candidate["last_frame"], occupied):
            continue
        placed.append({**candidate})
        used_events |= identities
        for index in range(candidate["first_frame"], candidate["last_frame"] + 1):
            occupied[index] = True
    placed.sort(key=lambda item: item["first_frame"])
    # Re-run the strict gate so picked blocks still obey every hard rule.
    return _validate_blocks(placed, events, frame_count, minimum)


def _schedule_report(mode, blocks, determined, undetermined):
    covered = {tuple(row["event_key"]) for block in blocks for row in block["events"]}
    issuable = all(tuple(row["event_key"]) in covered for row in determined)
    dropped = [
        {"actor": row["actor"], "board_number": row["board_number"], "board_word": row["board_word"],
         "reason": "No continuous observed run reaches the minimum reading length."}
        for row in determined if tuple(row["event_key"]) not in covered
    ]
    for row in undetermined:
        dropped.append({"actor": row["actor"], "board_number": row["board_number"], "board_word": row["board_word"],
                        "reason": "Origin not filmed; the raise cannot be confirmed from the locked frames."})
    return {"mode": mode, "issuable": issuable, "blocks": blocks, "dropped_events": dropped,
            "block_count": len(blocks), "frame_count": sum(b["last_frame"] - b["first_frame"] + 1 for b in blocks)}


def adopt_schedule(report, evidence, frame_count, minimum):
    if not report["issuable"]:
        raise InputError("That schedule is not issuable: a determined raise would be dropped.")
    return _validate_blocks(report["blocks"], evidence, frame_count, minimum)


# ---------------------------------------------------------------------------
# WebVTT rendering and parsing. Cue timing uses frame-boundary times measured
# from the cut start; the end frame itself is not part of the block.
# ---------------------------------------------------------------------------

def frame_seconds(index, rate):
    return index * rate.denominator / rate.numerator


def vtt_timestamp(seconds):
    total_ms = round(seconds * 1000)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def render_vtt(blocks, rate):
    lines = ["WEBVTT", ""]
    for index, block in enumerate(block for block in blocks):
        start = frame_seconds(block["first_frame"], rate)
        end = frame_seconds(block["last_frame"] + 1, rate)
        lines.append(f"{index + 1}")
        lines.append(f"{vtt_timestamp(start)} --> {vtt_timestamp(end)}")
        lines.append(block["text"])
        lines.append("")
    return "\n".join(lines).strip() + "\n"


_TIMING = re.compile(r"(\d{2}):(\d{2}):(\d{2})[.,](\d{3})\s+-->\s+(\d{2}):(\d{2}):(\d{2})[.,](\d{3})\s*$")


def _parse_timestamp(pieces):
    hour, minute, second, ms = (int(value) for value in pieces)
    return hour * 3600 + minute * 60 + second + ms / 1000


def parse_vtt(text):
    if not isinstance(text, str) or not text.lstrip().startswith("WEBVTT"):
        raise InputError("The returned file is not a WebVTT document.")
    blocks = []
    body = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    while i < len(body):
        line = body[i].strip()
        match = _TIMING.match(line)
        if not match:
            i += 1
            continue
        start = _parse_timestamp(match.groups()[:4])
        end = _parse_timestamp(match.groups()[4:])
        i += 1
        cue_lines = []
        while i < len(body) and body[i].strip():
            cue_lines.append(body[i].strip())
            i += 1
        if len(cue_lines) != 1:
            raise InputError("Each returned cue must contain one subtitle line.")
        blocks.append({"start_seconds": start, "end_seconds": end, "text": cue_lines[0]})
    if not blocks:
        raise InputError("The returned WebVTT contains no cues.")
    return blocks


_SIGNATURE = re.compile(r"^(?P<signatures>.+?):\s(?P<word>.+)$")
_PART = re.compile(r"^(?P<actor>[^#]+?)\s#(?P<number>\S+)$")


def parse_cue_text(text):
    match = _SIGNATURE.match(text.strip())
    if not match:
        raise InputError(f'Subtitle line "{text}" does not use "Actor #number: word".')
    parts = [piece.strip() for piece in match.group("signatures").split(" + ")]
    signatures = []
    for part in parts:
        piece = _PART.match(part)
        if not piece:
            raise InputError(f'Signature "{part}" does not use "Actor #number".')
        signatures.append({"actor": piece.group("actor").strip(), "board_number": piece.group("number").strip(),
                           "board_word": match.group("word").strip()})
    return signatures


def verify_returned_vtt(vtt_text, evidence, rate, frame_count, minimum, permission_window=None):
    """Verify a returned subtitle against the real locked frames.

    Times come from the file itself. They may slide inside the scene's
    permission window, but every printed frame still needs the observed raise,
    one block per frame, one signature per physical event, and the minimum
    continuous reading length.
    """
    window = permission_window or (0, frame_count - 1)
    low, high = window
    if not (0 <= low <= high < frame_count):
        raise InputError("The scene's permission window is outside the locked cut.")
    parsed = parse_vtt(vtt_text)
    frame_duration = rate.denominator / rate.numerator
    blocks = []
    findings = {"wrong_person": [], "overlap": [], "duplicate_signature": [], "undetermined": [], "timing": []}
    lookup = _event_lookup(evidence)
    used = set()
    for cue in parsed:
        start_index = round(cue["start_seconds"] / frame_duration)
        end_index = round(cue["end_seconds"] / frame_duration) - 1
        if abs(cue["start_seconds"] - frame_seconds(start_index, rate)) > 1e-6 or \
           abs(cue["end_seconds"] - frame_seconds(end_index + 1, rate)) > 1e-6:
            findings["timing"].append(f'Cue "{cue["text"]}" is not aligned to cut-frame boundaries.')
        signatures = parse_cue_text(cue["text"])
        resolved = []
        for signature in signatures:
            key = (signature["actor"], signature["board_number"], signature["board_word"])
            event = lookup.get(key)
            if event is None:
                # Same board word, credited to the wrong performer.
                same_word = [row for row in evidence if row["board_word"] == signature["board_word"]
                             and row["actor"] != signature["actor"]]
                if same_word:
                    findings["wrong_person"].append(
                        f'Cue "{cue["text"]}" credits {signature["actor"]} #{signature["board_number"]}, but the observed '
                        f'{signature["board_word"]} raise belongs to '
                        + ", ".join(sorted({row["actor"] for row in same_word})) + ".")
                else:
                    findings["wrong_person"].append(f'Cue "{cue["text"]}" has no supported raise in the locked frames.')
                continue
            identity = tuple(event["event_key"])
            if identity in used:
                findings["duplicate_signature"].append(
                    f'{event["actor"]} #{event["board_number"]} "{event["board_word"]}" signs again in cue "{cue["text"]}".')
            used.add(identity)
            resolved.append(event)
            if not event["determined"]:
                findings["undetermined"].append(
                    f'{event["actor"]} #{event["board_number"]} cannot be confirmed: the origin is missing on cut frames '
                    + ", ".join(str(i) for i in event["missing_origin_frames"]) + ".")
        blocks.append({"first_frame": start_index, "last_frame": end_index,
                       "events": [{"actor": s["actor"], "board_number": s["board_number"], "board_word": s["board_word"]}
                                  for s in signatures], "text": cue["text"], "resolved": resolved})
    for index, block in enumerate(blocks):
        out_of_bounds = block["first_frame"] < 0 or block["last_frame"] >= frame_count \
            or block["first_frame"] > block["last_frame"]
        if out_of_bounds or block["first_frame"] < low or block["last_frame"] > high:
            findings["timing"].append(
                f'Cue "{block["text"]}" uses cut frames {block["first_frame"]}-{block["last_frame"]}, outside the permission '
                f"window {low}-{high}.")
        if not out_of_bounds and block["last_frame"] - block["first_frame"] + 1 < minimum:
            findings["timing"].append(f'Cue "{block["text"]}" is under the {minimum}-frame minimum reading length.')
        for other in blocks[index + 1:]:
            if block["first_frame"] <= other["last_frame"] and other["first_frame"] <= block["last_frame"]:
                shared = max(block["first_frame"], other["first_frame"])
                findings["overlap"].append(
                    f'Cues "{block["text"]}" and "{other["text"]}" both occupy cut frame {shared}.')
        for event in block["resolved"]:
            for cut_index in range(max(0, block["first_frame"]), min(frame_count, block["last_frame"] + 1)):
                if cut_index in event["missing_origin_frames"]:
                    findings["undetermined"].append(
                        f'Cue "{block["text"]}" claims cut frame {cut_index}, where {event["actor"]}'
                        " has no filmed origin.")
                elif cut_index not in event["observed_frames"]:
                    findings["wrong_person"].append(
                        f'Cue "{block["text"]}" shows {event["actor"]} on cut frame {cut_index}, where that raise is not observed.')
    valid = not any(findings.values())
    return {"valid": valid, "findings": findings, "cues": [
        {k: v for k, v in block.items() if k != "resolved"} for block in blocks]}


def evidence_basis(blocks):
    """Cut frames and native sites backing each adopted subtitle line."""
    basis = []
    for block in blocks:
        rows = []
        for event in block["events"]:
            rows.append({"actor": event["actor"], "board_number": event["board_number"],
                         "board_word": event["board_word"],
                         "cut_frames": list(range(block["first_frame"], block["last_frame"] + 1)),
                         "frame_checks": [check for check in event["frame_checks"]
                                          if block["first_frame"] <= check["cut_frame"] <= block["last_frame"]]})
        basis.append({"text": block["text"], "mode": block["mode"],
                      "first_frame": block["first_frame"], "last_frame": block["last_frame"], "signatures": rows})
    return basis
