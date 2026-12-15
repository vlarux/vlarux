"""Local, reference-bound target selection. The picker never needs a web server."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field

from .models import Model, Text
from .tracking import Box, Tracker
from .visual import fingerprint


class Reference(Model):
    format: Literal["vlarux.boxes/1"] = "vlarux.boxes/1"
    profile: Text
    reference: Text
    frame: int = Field(ge=0)
    pixels: Text
    side_view: bool


class Marking(Reference):
    object_box: Box
    jaw_box: Box

    def build(self, profile: str, uid: str, frame: int, image: np.ndarray) -> Tracker:
        if (profile, uid, frame, fingerprint({frame: image})) != (
            self.profile,
            self.reference,
            self.frame,
            self.pixels,
        ):
            raise ValueError("Boxes do not match this calibration and reference frame")
        tracker = Tracker.build(profile, uid, frame, image, self.object_box, self.jaw_box)
        if self.side_view:
            tracker.format = "vlarux.side/1"
        return tracker


def write_picker(
    out: Path, profile: str, uid: str, frame: int, image: np.ndarray, *, side_view: bool
) -> None:
    ref = Reference(
        profile=profile,
        reference=uid,
        frame=frame,
        pixels=fingerprint({frame: image}),
        side_view=side_view,
    )
    data = BytesIO()
    Image.fromarray(image).save(data, format="PNG")
    template = Path(__file__).with_name("marking.html").read_text(encoding="utf8")
    page = template.replace("__IMAGE__", base64.b64encode(data.getvalue()).decode("ascii"))
    page = page.replace("__IDENTITY__", ref.model_dump_json().replace("<", r"\u003c"))
    with out.open("x", encoding="utf8") as stream:
        stream.write(page)
