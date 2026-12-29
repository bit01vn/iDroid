# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure image comparison and frame freshness checks for local scene probes."""
from dataclasses import dataclass

from PIL import ImageChops, ImageStat


def crop_image(image):
    image = image.convert("RGB")
    width, height = image.size
    return image.crop((int(width * .10), int(height * .58),
                       int(width * .90), int(height * .80))).resize((96, 32))


def distance(left, right):
    return sum(ImageStat.Stat(ImageChops.difference(left, right)).mean) / 3


def frame_diff_rms(a, b):
    width, height = a.size
    box = (0, int(height * .05), width, height)
    rms = ImageStat.Stat(ImageChops.difference(a.crop(box), b.crop(box))).rms
    return sum(rms) / len(rms)


def classify(frame, references, threshold=20, margin=6):
    values = [distance(frame, reference) for reference in references]
    if len(values) < 2:
        raise ValueError("at least two references are required")
    ranked = sorted(range(len(values)), key=values.__getitem__)
    winner, runner_up = ranked[:2]
    return winner if values[winner] < threshold and values[winner] + margin < values[runner_up] else None


@dataclass(frozen=True)
class FrameIdentity:
    stream: str
    revision: int
    published_ns: int


def parse_identity(headers):
    try:
        stream = headers["X-Frame-Stream"]
        revision = int(headers["X-Frame-Revision"])
        published_ns = int(headers["X-Frame-Monotonic-Ns"])
        if not stream or revision <= 0 or published_ns <= 0:
            return None
        return FrameIdentity(stream, revision, published_ns)
    except (KeyError, TypeError, ValueError):
        return None


class SceneConfirmation:
    """Confirm a scene only after two consecutive distinct published frames."""
    def __init__(self, expected, baseline):
        self.expected = expected
        self.last = baseline
        self.matches = 0
        self.first_match = None

    def observe(self, identity, scene, elapsed):
        if identity is None:
            self.matches = 0
            self.first_match = None
            return False
        if self.last is not None:
            if identity.stream != self.last.stream or identity.revision < self.last.revision:
                self.last = identity
                self.matches = 0
                self.first_match = None
                return False
            if identity.revision == self.last.revision:
                return self.matches >= 2
        self.last = identity
        if scene != self.expected:
            self.matches = 0
            self.first_match = None
            return False
        if not self.matches:
            self.first_match = elapsed
        self.matches += 1
        return self.matches >= 2
