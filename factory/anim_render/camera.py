"""Camera. Scenes are drawn onto an oversized canvas; the camera is a
viewport rect (center + half-width, aspect-locked) that pans/zooms over
time and gets cropped+resized to the final output resolution each frame.
Deterministic, cheap, and keeps character/diagram drawing code independent
of camera motion."""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image

from factory.anim_render.easing import ease_in_out, interp_keyframes


@dataclass
class CameraKeyframe:
    t: float
    cx: float
    cy: float
    half_w: float  # half-width of the visible viewport in canvas units


class Camera:
    def __init__(self, keyframes: list[CameraKeyframe], aspect_ratio: float):
        self.keyframes = sorted(keyframes, key=lambda k: k.t)
        self.aspect_ratio = aspect_ratio  # width / height

    def viewport_at(self, t: float) -> tuple[float, float, float, float]:
        cx = interp_keyframes([(k.t, k.cx) for k in self.keyframes], t)
        cy = interp_keyframes([(k.t, k.cy) for k in self.keyframes], t)
        half_w = interp_keyframes([(k.t, k.half_w) for k in self.keyframes], t)
        half_h = half_w / self.aspect_ratio
        return cx - half_w, cy - half_h, cx + half_w, cy + half_h

    def apply(self, canvas: Image.Image, t: float, out_size: tuple[int, int]) -> Image.Image:
        left, top, right, bottom = self.viewport_at(t)
        cw, ch = canvas.size
        left = max(0, min(cw, left))
        right = max(0, min(cw, right))
        top = max(0, min(ch, top))
        bottom = max(0, min(ch, bottom))
        if right - left < 2 or bottom - top < 2:
            crop = canvas
        else:
            crop = canvas.crop((left, top, right, bottom))
        return crop.resize(out_size, Image.LANCZOS)
