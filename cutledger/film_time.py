"""Source frame numbering, rational camera rates and edit interchange."""

from dataclasses import dataclass
from fractions import Fraction
import re

from .values import InputError, integer


RATE_NAMES = ("23.976", "24", "25", "29.97 DF", "30", "50", "59.94 DF", "60")
_RATES = (
    (24000, 1001, 24, 0),
    (24, 1, 24, 0),
    (25, 1, 25, 0),
    (30000, 1001, 30, 2),
    (30, 1, 30, 0),
    (50, 1, 50, 0),
    (60000, 1001, 60, 4),
    (60, 1, 60, 0),
)
_TC = re.compile(r"(\d\d):(\d\d):(\d\d)([:;])(\d\d)\Z")


@dataclass(frozen=True)
class Rate:
    name: str
    numerator: int
    denominator: int
    nominal: int
    skipped: int

    @classmethod
    def parse(cls, value):
        if value not in RATE_NAMES:
            raise InputError("Choose a supported source frame rate.")
        return cls(value, *_RATES[RATE_NAMES.index(value)])

    @property
    def timebase(self):
        return Fraction(self.denominator, self.numerator)

    @property
    def frames_per_day(self):
        return self.nominal * 86_400 - self.skipped * 1296

    def source_index(self, card):
        chosen = _TC.fullmatch(card) if isinstance(card, str) else None
        if not chosen:
            raise InputError("Use source timecode HH:MM:SS:FF, with a semicolon for drop-frame.")
        hour, minute, second, frame = (int(chosen.group(i)) for i in (1, 2, 3, 5))
        if hour > 23 or minute > 59 or second > 59 or frame >= self.nominal:
            raise InputError("This source timecode is outside the camera's supported frame range.")
        if (chosen.group(4) == ";") != bool(self.skipped):
            raise InputError("The source timecode separator does not match the selected rate.")
        if self.skipped and minute % 10 and second == 0 and frame < self.skipped:
            raise InputError("That frame number is omitted by drop-frame numbering.")
        all_minutes = hour * 60 + minute
        count = ((all_minutes * 60 + second) * self.nominal) + frame
        return count - self.skipped * (all_minutes - all_minutes // 10)

    def timecode(self, continuous):
        count = integer(continuous, "Source frame", 0, self.frames_per_day - 1)
        if self.skipped:
            ten_minutes = 600 * self.nominal - 9 * self.skipped
            per_minute = 60 * self.nominal - self.skipped
            groups, remainder = divmod(count, ten_minutes)
            later_minutes = max(0, (remainder - self.skipped) // per_minute)
            count += self.skipped * (9 * groups + later_minutes)
        seconds, frame = divmod(count, self.nominal)
        whole_minutes, second = divmod(seconds, 60)
        hour, minute = divmod(whole_minutes, 60)
        sep = ";" if self.skipped else ":"
        return f"{hour:02}:{minute:02}:{second:02}{sep}{frame:02}"

    def length_seconds(self, frames):
        return str(self.timebase * frames)

    def valid_run(self, first, length):
        if first + length >= self.frames_per_day:
            raise InputError("A take must finish before timecode wraps at midnight.")


def read_timecode_range(shot, first_index, last_index):
    rate = Rate.parse(shot["rate"])
    first = shot["source_start"] + first_index
    last = shot["source_start"] + last_index
    return {
        "source_in": rate.timecode(first),
        "source_out_exclusive": rate.timecode(last + 1),
        "source_last": rate.timecode(last),
        "frames": last_index - first_index + 1,
        "duration_seconds": rate.length_seconds(last_index - first_index + 1),
    }
