"""End-to-end checks for the cue-card subtitle handoff (run with python3 -I)."""

import json
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cutledger.cue_demo import (  # noqa: E402
    CUE_FRAME_COUNT, ELI_LABEL_XY, ELI_NUMBER_XY, ELI_STATE_XY,
    MIR_LABEL_XY, MIR_NUMBER_XY, MIR_STATE_XY, RAISED_RGB, LOWERED_RGB,
    MIR_LABEL_RGB, MIR_NUMBER_RGB, ELI_LABEL_RGB, ELI_NUMBER_RGB, render_cue_frame,
)
from cutledger.cue_workflow import analyse, adopt, exercise_sheet, init_cue_exercise, verify_delivery  # noqa: E402
from cutledger.film_store import FilmStore  # noqa: E402
from cutledger.store import WorkspaceStore  # noqa: E402
from cutledger.values import InputError  # noqa: E402
from cutledger import cue  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print(f"  ok - {message}")


with tempfile.TemporaryDirectory() as tmp:
    data_dir = Path(tmp) / "data"
    workspaces = WorkspaceStore(str(data_dir))
    film = FilmStore(workspaces)

    print("renderer pixel truth")
    for index in range(CUE_FRAME_COUNT):
        photo, support = render_cue_frame(index)
        check(photo.shape == (360, 640, 3), f"frame {index} is 640x360 RGB")
        for xy in (MIR_LABEL_XY, MIR_NUMBER_XY, MIR_STATE_XY, ELI_LABEL_XY, ELI_NUMBER_XY, ELI_STATE_XY):
            check(bool(support[xy[1], xy[0]]) ^ (index == 2 and xy[0] >= 400),
                  f"frame {index} support at {xy}")
    photo1, _ = render_cue_frame(1)
    check(tuple(photo1[MIR_STATE_XY[1], MIR_STATE_XY[0]]) == RAISED_RGB, "frame 1 Mira state is raised gold")
    check(tuple(photo1[ELI_STATE_XY[1], ELI_STATE_XY[0]]) == LOWERED_RGB, "frame 1 Eli state is lowered slate")
    check(tuple(photo1[MIR_NUMBER_XY[1], MIR_NUMBER_XY[0]]) == MIR_NUMBER_RGB, "frame 1 Mira number block colour")
    check(tuple(photo1[ELI_LABEL_XY[1], ELI_LABEL_XY[0]]) == ELI_LABEL_RGB, "frame 1 Eli label colour")
    photo3, _ = render_cue_frame(3)
    check(tuple(photo3[ELI_STATE_XY[1], ELI_STATE_XY[0]]) == RAISED_RGB, "frame 3 Eli state is raised gold")
    photo2, support2 = render_cue_frame(2)
    check(not bool(support2[ELI_STATE_XY[1], ELI_STATE_XY[0]]), "frame 2 Eli origin is masked")

    print("exercise bootstrap")
    boot = init_cue_exercise(film, workspaces)
    check(boot["frame_count"] == 10, "locked cut has ten frames")
    scene_id, edit_id = boot["scene_id"], boot["edit_id"]
    boot2 = init_cue_exercise(film, workspaces)
    check(boot2["scene_id"] == scene_id, "bootstrap is idempotent on the same data root")
    sheet = exercise_sheet()

    print("analysis and schedules")
    from cutledger.cue_store import CueStore
    cues = CueStore(workspaces)
    analysis = analyse(film, cues, workspaces, scene_id, edit_id, sheet)
    evidence = {(row["actor"], row["board_number"]): row for row in analysis["evidence"]}
    mira, eli = evidence[("Mira", "17")], evidence[("Eli", "29")]
    check(mira["observed_frames"] == [1, 2, 3, 4, 5, 6], "Mira observed raise frames")
    check(eli["observed_frames"] == [3, 4, 5, 6, 7, 8], "Eli observed raise frames")
    check(eli["missing_origin_frames"] == [2], "Eli frame 2 recorded as origin missing")
    check(mira["mismatch_frames"] == [7, 8], "Mira frames 7-8 are mismatches (card down)")
    check(eli["mismatch_frames"] == [1], "Eli frame 1 is a mismatch (lowered)")
    check(mira["frame_checks"][0]["sites"][2]["actual_rgb"] == list(RAISED_RGB),
          "frame check stores actual native state colour")

    single, joint = analysis["schedules"]["single"], analysis["schedules"]["joint"]
    check(single["issuable"], "single-signature schedule is issuable")
    check(joint["issuable"], "joint-signature schedule is issuable")
    check(len(single["blocks"]) == 2, "single schedule keeps two separate blocks")
    check(single["blocks"][0]["text"] == "Mira #17: HOLD", "single first block text")
    check(single["blocks"][1]["text"] == "Eli #29: HOLD", "single second block text")
    check(single["blocks"][0]["first_frame"] == 1 and single["blocks"][1]["first_frame"] >= 3,
          "Mira's block appears before Eli's in observed order")
    check((single["blocks"][0]["first_frame"], single["blocks"][0]["last_frame"]) == (1, 4),
          "Mira keeps the earliest four-frame window so the later raise still fits")
    check((single["blocks"][1]["first_frame"], single["blocks"][1]["last_frame"]) == (5, 8),
          "Eli takes the next continuous four-frame window without overlap")
    check(len(joint["blocks"]) == 1, "joint schedule uses one block")
    jb = joint["blocks"][0]
    check(jb["text"] == "Mira #17 + Eli #29: HOLD", "joint text names both signatures")
    check((jb["first_frame"], jb["last_frame"]) == (3, 6), "joint block is the real four-frame overlap")
    check(joint["dropped_events"] == [], "joint schedule drops nothing in this exercise")

    print("vtt rendering and timing")
    from cutledger.film_time import Rate
    rate = Rate.parse("25")
    vtt = cue.render_vtt(single["blocks"], rate)
    check(vtt.startswith("WEBVTT\n"), "vtt header")
    check("00:00:00.040 --> 00:00:00.200" in vtt, "first cue spans cut frames 1..4 (end exclusive)")
    check("00:00:00.200 --> 00:00:00.360" in vtt, "second cue spans cut frames 5..8")

    print("adopt single track and reopen")
    saved = adopt(film, cues, workspaces, scene_id, edit_id, {**sheet, "mode": "single"})
    check(len(saved["blocks"]) == 2, "adopted single track has two blocks")
    check(saved["basis"][0]["signatures"][0]["frame_checks"][0]["cut_frame"] == 1,
          "reopen basis binds each line to real cut frames")
    check(saved["dropped"]["mode"] == "joint", "lock keeps the rejected schedule's contents")
    check(saved["dropped"]["blocks"][0]["text"] == "Mira #17 + Eli #29: HOLD",
          "rejected joint block text retained in lock record")

    print("delivery: conforming return")
    good_zip = BytesIO()
    with zipfile.ZipFile(good_zip, "w") as z:
        z.writestr("subtitles.vtt", vtt)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, good_zip.getvalue())
    check(report["valid"], "conforming VTT passes delivery verification")
    check(report["picture"] is None, "subtitle-only ZIP does not require picture members")

    print("delivery: full editor lock ZIP keeps the picture gate")
    from cutledger import paper_edit
    edit_row = film.edit(scene_id, edit_id)
    picture_zip = paper_edit.make_package(film, scene_id, edit_row)
    full_zip = BytesIO()
    with zipfile.ZipFile(BytesIO(picture_zip)) as src, zipfile.ZipFile(full_zip, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, src.read(info.filename))
        dst.writestr("subtitles.vtt", vtt)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, full_zip.getvalue())
    check(report["valid"], "full lock ZIP with VTT passes")
    check(report["picture"] and report["picture"]["valid"] and report["picture"]["frame_count"] == 10,
          "the editor's picture package is still checked frame by frame")
    tampered = bytearray(picture_zip)
    with zipfile.ZipFile(BytesIO(bytes(tampered))) as probe:
        frame_member = next(name for name in probe.namelist() if name.startswith("frames/") and name.endswith(".source"))
    broken = BytesIO()
    with zipfile.ZipFile(BytesIO(picture_zip)) as src, zipfile.ZipFile(broken, "w") as dst:
        for info in src.infolist():
            payload = src.read(info.filename)
            if info.filename == frame_member:
                payload = bytes(payload[:40]) + bytes([payload[40] ^ 1]) + bytes(payload[41:])
            dst.writestr(info, payload)
        dst.writestr("subtitles.vtt", vtt)
    try:
        verify_delivery(film, cues, workspaces, scene_id, edit_id, broken.getvalue())
        raised = False
    except InputError:
        raised = True
    check(raised, "a changed original inside the returned lock ZIP is rejected")

    print("delivery: wrong-person attribution on same word")
    swapped = vtt.replace("Mira #17: HOLD", "Eli #17: HOLD")
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", swapped)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"], "wrong-person cue rejected")
    check(any("wrong" in item.lower() or "belongs to" in item for item in report["findings"]["wrong_person"]),
          "wrong-person finding names the attribution error")

    print("delivery: duplicate signature across two cues")
    dup = vtt + "\n3\n00:00:00.360 --> 00:00:00.520\nMira #17: HOLD\n"
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", dup)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"] and report["findings"]["duplicate_signature"], "duplicate signing rejected")

    print("delivery: overlapping cues")
    overlap = "WEBVTT\n\n1\n00:00:00.040 --> 00:00:00.200\nMira #17: HOLD\n\n" \
              "2\n00:00:00.120 --> 00:00:00.200\nEli #29: HOLD\n"
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", overlap)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"] and report["findings"]["overlap"], "overlap rejected")

    print("delivery: cue reaching a frame without the observed raise")
    overreach = "WEBVTT\n\n1\n00:00:00.040 --> 00:00:00.360\nMira #17: HOLD\n"
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", overreach)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"], "cue beyond observed raise rejected")

    print("delivery: cue crossing the missing-origin frame for Eli")
    missing = "WEBVTT\n\n1\n00:00:00.040 --> 00:00:00.280\nEli #29: HOLD\n"
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", missing)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"] and report["findings"]["undetermined"], "missing-origin frame cannot be signed")

    print("delivery: slide inside permission window stays valid")
    # Eli block shifted to frames 4..8 (still all observed, length 5 >= 4).
    slid = "WEBVTT\n\n1\n00:00:00.160 --> 00:00:00.360\nEli #29: HOLD\n"
    good_zip = BytesIO()
    with zipfile.ZipFile(good_zip, "w") as z:
        z.writestr("subtitles.vtt", slid)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, good_zip.getvalue(), window=(0, 9))
    check(report["valid"], "slid cue inside window accepted")
    report2 = verify_delivery(film, cues, workspaces, scene_id, edit_id, good_zip.getvalue(), window=(5, 9))
    check(not report2["valid"] and report2["findings"]["timing"], "same slide rejected by narrower window")

    print("delivery: under minimum reading length")
    short = "WEBVTT\n\n1\n00:00:00.120 --> 00:00:00.240\nMira #17: HOLD\n"
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", short)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"] and report["findings"]["timing"], "three-frame cue rejected under four-frame minimum")

    print("delivery: same picture and text but a different block count is rejected")
    merged = "WEBVTT\n\n1\n00:00:00.040 --> 00:00:00.360\nMira #17 + Eli #29: HOLD\n"
    bad_zip = BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("subtitles.vtt", merged)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, bad_zip.getvalue())
    check(not report["valid"], "one merged joint cue cannot replace the adopted two-block single track")
    check(len(report["cues"]) == 1, "verifier reads the file's real cue count rather than the saved lock's")

    print("joint option adoption")
    saved_joint = adopt(film, cues, workspaces, scene_id, edit_id, {**sheet, "mode": "joint"})
    check(len(saved_joint["blocks"]) == 1 and saved_joint["blocks"][0]["first_frame"] == 3,
          "joint lock adopts the real overlap")
    jvtt = saved_joint["vtt"]
    check("Mira #17 + Eli #29: HOLD" in jvtt, "joint vtt text")
    good_zip = BytesIO()
    with zipfile.ZipFile(good_zip, "w") as z:
        z.writestr("subtitles.vtt", jvtt)
    report = verify_delivery(film, cues, workspaces, scene_id, edit_id, good_zip.getvalue())
    check(report["valid"], "joint VTT re-verifies against the real overlap frames")

    print("reopen persistence")
    reopened = cues.open(scene_id, saved_joint["id"])
    check(reopened["vtt"] == jvtt, "reopened lock returns same VTT")
    check(reopened["basis"][0]["signatures"][1]["frame_checks"][0]["cut_frame"] == 3,
          "reopened basis keeps per-frame native evidence")

print("\nAll cue-card workflow checks passed.")
