"""Procedural cinematic teaching stills. No live footage or likenesses."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .frame import Frame, Scene


TITLE = "Last signal"
TRAINING_SOURCE = "cutledger-last-signal-v1"
TRAINING_LABEL = "Last signal · continuity exercise"
WIDTH, HEIGHT = 640, 360
SIZE = (WIDTH, HEIGHT)
CAST = {"Mira": (232, 137, 86), "Eli": (79, 163, 181)}
SHOTS = (
    {"slug": "A01", "name": "Arrival · master", "composition": "wide", "side": 1, "beat": "arrival"},
    {"slug": "A02", "name": "Mira · radio line", "composition": "mira", "side": 1, "beat": "line"},
    {"slug": "A03", "name": "Eli · near reaction", "composition": "eli", "side": 1, "beat": "reaction"},
    {"slug": "B01", "name": "Eli · reverse reaction", "composition": "eli", "side": -1, "beat": "reaction"},
    {"slug": "B02", "name": "Reverse two-shot", "composition": "wide", "side": -1, "beat": "bridge"},
    {"slug": "B03", "name": "Eli · radio insert", "composition": "insert", "side": -1, "beat": "bridge"},
)


def png(photo, mode=None):
    stream = BytesIO()
    Image.fromarray(np.asarray(photo), mode=mode).save(stream, format="PNG")
    return stream.getvalue()


def _background(force):
    yy, xx = np.indices((HEIGHT, WIDTH))
    rng = np.random.default_rng(2414 + force)
    gradient = np.clip(1 - abs(xx - 294) / 830 - yy / 1100, 0, 1)
    lamp = np.exp(-((xx - 505) / 125) ** 2 - ((yy - 110) / 150) ** 2)
    gr = rng.normal(0, 1.5, gradient.shape)
    layers = (23 + 37 * gradient + 35 * lamp, 29 + 38 * gradient + 30 * lamp, 36 + 36 * gradient + 18 * lamp)
    return Image.fromarray(np.rint(np.stack([layer + gr for layer in layers], -1)).clip(0, 255).astype(np.uint8))


def _architecture(draw, index, side):
    draw.polygon([(0, 273), (640, 252), (640, 360), (0, 360)], fill=(26, 30, 36))
    vanishing = 308 if side > 0 else 365
    for stop in (68, 198, 450, 610):
        draw.line([(vanishing, 247), (stop, 360)], fill=(40, 45, 49), width=2)
    draw.rectangle((27, 48, 171, 223), fill=(31, 56, 68), outline=(108, 108, 101), width=3)
    for x in (74, 122):
        draw.line((x, 50, x, 222), fill=(55, 74, 79), width=5)
    for y in (104, 161):
        draw.line((28, y, 169, y), fill=(55, 74, 79), width=5)
    draw.rectangle((479, 54, 567, 176), fill=(55, 43, 40), outline=(148, 105, 69), width=3)
    draw.line((487, 100, 557, 100), fill=(175, 123, 74), width=3)
    draw.rectangle((470, 170, 577, 197), fill=(55, 51, 46))
    for i in range(4):
        size = 5 + (i + 2 * index) % 4
        top = 176 + (i % 2) * 4
        x = 487 + 20 * i
        draw.ellipse((x, top, x + size, top + size), fill=(187, 117, 67) if i < 2 else (86, 142, 120))
    draw.rectangle((0, 294, 640, 306), fill=(46, 45, 45))
    draw.line((0, 295, 640, 295), fill=(93, 83, 72), width=2)


def _person(draw, x, y, scale, look, actor, pose):
    def p(dx, dy):
        return x + round(dx * scale), y + round(dy * scale)

    jacket = (63, 103, 111) if actor == "Eli" else (122, 75, 59)
    skin = (159, 117, 94) if actor == "Eli" else (187, 137, 104)
    draw.polygon([p(-55, 146), p(-46, 63), p(-16, 39), p(16, 39), p(43, 56), p(64, 146)], fill=jacket)
    draw.polygon([p(-20, 54), p(0, 67), p(22, 54), p(17, 92), p(-6, 111)], fill=(45, 42, 40))
    draw.ellipse([p(-21, -20), p(21, 35)], fill=skin)
    draw.pieslice([p(-24, -24), p(23, 13)], 179, 344, fill=(53, 44, 42))
    draw.polygon([p(14 * look, 0), p(24 * look, 11), p(14 * look, 14)], fill=skin)
    eye = p(10 * look, 3)
    draw.line([p(6 * look, 2), p(13 * look, 2)], fill=(29, 33, 38), width=3)
    draw.line([p(7 * look, 21 + (pose % 2)), p(15 * look, 21)], fill=(100, 64, 59), width=2)
    mark = p(-22 * look, 79)
    draw.rectangle((mark[0] - 3, mark[1] - 3, mark[0] + 3, mark[1] + 3), fill=CAST[actor])
    hand = p(38 * look, 116 - pose * 5)
    draw.line([p(23 * look, 99), hand], fill=jacket, width=max(5, int(14 * scale)))
    draw.ellipse((hand[0] - 5, hand[1] - 5, hand[0] + 5, hand[1] + 5), fill=skin)
    return {"mark": mark, "eye": eye, "look": p(24 * look, 9), "hand": hand}


def _radio(draw, x, y, on):
    draw.rounded_rectangle((x - 22, y - 10, x + 22, y + 13), radius=3, fill=(41, 46, 49), outline=(126, 125, 114), width=2)
    draw.line((x - 18, y - 10, x - 23, y - 39), fill=(107, 111, 107), width=3)
    for off in (4, 8, 12):
        draw.line((x - 12, y - 7 + off, x + 2, y - 7 + off), fill=(88, 89, 84), width=2)
    draw.rectangle((x + 8, y - 4, x + 16, y + 4), fill=(210, 186, 82) if on else (112, 105, 89))
    return x + 12, y


def render_still(shot_index, index):
    shot = SHOTS[shot_index]
    side = shot["side"]
    image = _background(index + shot_index * 17)
    draw = ImageDraw.Draw(image)
    _architecture(draw, index, side)
    composition = shot["composition"]
    people = {}
    if composition == "wide":
        for i, actor in enumerate(("Mira", "Eli")):
            look = (1 - 2 * i) * side
            people[actor] = _person(draw, 321 - look * 128 + 2 * index, 178, .86, look, actor, index)
    elif composition in ("mira", "eli"):
        actor = composition.title()
        look = side if actor == "Mira" else -side
        people[actor] = _person(draw, 320 - look * 36 + 2 * index, 145, 1.56, look, actor, index)
    radio = _radio(draw, 324 + (index % 3), 267 if composition != "insert" else 180, index >= 3)
    if shot["slug"] == "B01" and 1 <= index <= 3:
        draw.ellipse((418, 178, 438, 198), fill=(206, 109, 218), outline=(251, 177, 243), width=2)
    if composition == "insert":
        draw.rounded_rectangle((208, 111, 425, 237), radius=22, outline=(86, 94, 83), width=2)
    draw.rectangle((0, 0, WIDTH, 10), fill=(20, 22, 25))
    draw.rectangle((0, HEIGHT - 9, WIDTH, HEIGHT), fill=(20, 22, 25))
    photo = np.asarray(image)
    support = np.ones((HEIGHT, WIDTH), bool)
    if shot["slug"] == "B02" and index == 2:
        actor_x, actor_y = people["Mira"]["mark"]
        support[actor_y - 5:actor_y + 6, actor_x - 5:actor_x + 6] = False
    if shot["slug"] == "A03" and index == 4:
        support[:55, :37] = False
    return photo, support, people, radio


def training_frames():
    time = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    for shot_index, shot in enumerate(SHOTS):
        for index in range(5):
            photo, support, people, radio = render_still(shot_index, index)
            timestamp = time + timedelta(seconds=shot_index * 15 + index)
            metadata = Scene.read({
                "name": f'{shot["slug"]} / frame {index + 1:02}',
                "captured_at": timestamp.isoformat(),
                "orientation": "upright",
                "light_mode": "diffuse",
                "specimen_kind": "film-frame",
                "specimen_part": "frame",
                "board_code": "R-01",
                "take_code": shot["slug"],
                "notes": "Procedural exercise still. Unsupported sites are supplied in the separate detector mask.",
            }, synthetic=True)
            frame = Frame(photo, support, metadata, png(photo), png(support.astype(np.uint8) * 255))
            yield shot, index, frame, people, radio


def survey_frames():
    return (entry[2] for entry in training_frames())
