"""Procedural cue-card teaching stills. No live footage or real likenesses.

The silent rehearsal locks a ten-frame 25 fps two-shot. Each frame is a native
640 x 360 raster with two performers, a wardrobe label, a board-number colour
block and a board-state block per performer. The state block is the raised
gold colour while a card is actually held, and the lowered slate colour when
the card is down. Everything is painted from explicit frame actions so the
verification engine reads real source pixels rather than a hidden answer key.
"""

from datetime import datetime, timedelta, timezone
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw

from .frame import Frame, Scene


CUE_SOURCE = "cutledger-cue-card-lock-v1"
CUE_LABEL = "Cue-card lock · subtitle exercise"
CUE_RATE = "25"
CUE_FRAME_COUNT = 10
WIDTH, HEIGHT = 640, 360
# Numbered from cut frame zero; the end frame is exclusive.
MIR_LABEL_XY = (146, 233)
MIR_NUMBER_XY = (176, 256)
MIR_STATE_XY = (188, 279)
ELI_LABEL_XY = (455, 233)
ELI_NUMBER_XY = (478, 256)
ELI_STATE_XY = (490, 279)
MIR_LABEL_RGB = (229, 139, 92)
MIR_NUMBER_RGB = (200, 72, 92)
ELI_LABEL_RGB = (88, 164, 184)
ELI_NUMBER_RGB = (80, 137, 231)
RAISED_RGB = (245, 204, 90)
LOWERED_RGB = (77, 83, 89)
# Exercise action truth. Mira raises HOLD (#17) first; Eli's matching HOLD
# (#29) overlaps for four continuous cut frames, then only Eli remains.
CUE_ACTIONS = (
    {"mira": "down", "eli": "down"},   # 0
    {"mira": "raise", "eli": "down"},  # 1
    {"mira": "raise", "eli": "down"},  # 2
    {"mira": "raise", "eli": "raise"}, # 3
    {"mira": "raise", "eli": "raise"}, # 4
    {"mira": "raise", "eli": "raise"}, # 5
    {"mira": "raise", "eli": "raise"}, # 6
    {"mira": "down", "eli": "raise"},  # 7
    {"mira": "down", "eli": "raise"},  # 8
    {"mira": "down", "eli": "down"},   # 9
)
# One frame deliberately leaves Eli's three sites outside the measured support,
# so a raise claim there has to be recorded as "origin not filmed" rather than
# guessed. Everything else is fully supported.
MISSING_ORIGIN_FRAME = 2
MISSING_ORIGIN_ACTOR = "eli"


def png(photo):
    stream = BytesIO()
    Image.fromarray(np.asarray(photo)).save(stream, format="PNG")
    return stream.getvalue()


def _background(index):
    yy, xx = np.indices((HEIGHT, WIDTH))
    rng = np.random.default_rng(9102 + index)
    gradient = np.clip(1 - abs(xx - 320) / 900 - yy / 1200, 0, 1)
    noise = rng.normal(0, 1.4, gradient.shape)
    layers = (28 + 34 * gradient + noise, 32 + 36 * gradient + noise, 39 + 34 * gradient + noise)
    return Image.fromarray(np.rint(np.stack(layers, -1)).clip(0, 255).astype(np.uint8))


def _stage(draw):
    draw.polygon([(0, 268), (640, 258), (640, 360), (0, 360)], fill=(24, 28, 33))
    draw.rectangle((0, 296, 640, 308), fill=(44, 43, 43))
    draw.line((0, 297, 640, 297), fill=(90, 81, 70), width=2)
    draw.rectangle((36, 44, 176, 214), fill=(33, 54, 66), outline=(104, 104, 98), width=3)
    draw.rectangle((472, 48, 600, 210), fill=(52, 42, 40), outline=(146, 105, 69), width=3)


def _solid(draw, xy, rgb, half=4):
    x, y = xy
    draw.rectangle((x - half, y - half, x + half, y + half), fill=tuple(int(v) for v in rgb))


def _performer(draw, side, index, action, label_rgb, number_rgb, label_xy, number_xy, state_xy):
    """Paint a stylised performer plus the three cue evidence blocks.

    side is -1 (stage left/Mira) or +1 (stage right/Eli). The card itself is
    drawn only while raised; the state block colour always reports the actual
    physical state, including a lowered card.
    """
    centre_x = 190 if side < 0 else 450
    jacket = (122, 75, 59) if side < 0 else (63, 103, 111)
    skin = (187, 137, 104) if side < 0 else (159, 117, 94)
    drift = 2 * (index % 3)
    x = centre_x + side * drift
    draw.polygon([(x - 60, 262), (x - 48, 150), (x - 16, 124), (x + 16, 124), (x + 44, 142), (x + 62, 262)], fill=jacket)
    draw.ellipse((x - 22, 96, x + 22, 142), fill=skin)
    draw.pieslice((x - 25, 92, x + 24, 130), 179, 344, fill=(53, 44, 42))
    raised = action == "raise"
    if raised:
        # The held board: a pale placard with the board text area above the hand.
        card_left, card_top, card_right, card_bottom = x - 46, 168, x + 46, 226
        draw.rounded_rectangle((card_left, card_top, card_right, card_bottom), radius=6,
                               fill=(232, 228, 214), outline=(126, 118, 98), width=2)
        draw.rectangle((card_left + 10, card_top + 12, card_right - 10, card_top + 26), fill=tuple(number_rgb))
        hand_y = 232
        draw.line((x - 18, 246, x - 8, hand_y), fill=jacket, width=12)
        draw.line((x + 18, 246, x + 8, hand_y), fill=jacket, width=12)
        draw.ellipse((x - 16, hand_y - 8, x, hand_y + 8), fill=skin)
        draw.ellipse((x, hand_y - 8, x + 16, hand_y + 8), fill=skin)
    else:
        # Card lowered out of frame; the arm rests at the performer's side.
        draw.line((x + 34 * side, 180, x + 44 * side, 244), fill=jacket, width=12)
        hand_x = x + 45 * side
        draw.ellipse((hand_x - 7, 240, hand_x + 7, 254), fill=skin)
    # The clapper evidence blocks are painted last at their fixed native
    # coordinates so the field sheet can address them on every cut frame.
    _solid(draw, label_xy, label_rgb)
    _solid(draw, number_xy, number_rgb)
    _solid(draw, state_xy, RAISED_RGB if raised else LOWERED_RGB)


def render_cue_frame(index):
    action = CUE_ACTIONS[index]
    image = _background(index)
    draw = ImageDraw.Draw(image)
    _stage(draw)
    _performer(draw, -1, index, action["mira"], MIR_LABEL_RGB, MIR_NUMBER_RGB,
               MIR_LABEL_XY, MIR_NUMBER_XY, MIR_STATE_XY)
    _performer(draw, 1, index, action["eli"], ELI_LABEL_RGB, ELI_NUMBER_RGB,
               ELI_LABEL_XY, ELI_NUMBER_XY, ELI_STATE_XY)
    draw.rectangle((0, 0, WIDTH, 8), fill=(20, 22, 25))
    draw.rectangle((0, HEIGHT - 8, WIDTH, HEIGHT), fill=(20, 22, 25))
    photo = np.asarray(image)
    support = np.ones((HEIGHT, WIDTH), bool)
    if index == MISSING_ORIGIN_FRAME:
        for xy in (ELI_LABEL_XY, ELI_NUMBER_XY, ELI_STATE_XY):
            x, y = xy
            support[y - 5:y + 6, x - 5:x + 6] = False
    return photo, support


def cue_frames():
    start = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    for index in range(CUE_FRAME_COUNT):
        photo, support = render_cue_frame(index)
        timestamp = start + timedelta(seconds=index / 25)
        from .frame import Scene
        scene = Scene.read({
            "name": f"C01 / frame {index:02d}",
            "captured_at": timestamp.isoformat(),
            "orientation": "upright",
            "light_mode": "diffuse",
            "specimen_kind": "film-frame",
            "specimen_part": "frame",
            "board_code": "CUE-01",
            "take_code": "C01",
            "notes": "Procedural cue-card exercise still. Masked sites have no filmed origin.",
        }, synthetic=True)
        yield index, Frame(photo, support, scene, png(photo), png(support.astype(np.uint8) * 255))
