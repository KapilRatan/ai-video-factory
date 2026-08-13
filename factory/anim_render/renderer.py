"""Procedural scene renderer.

This module owns the actual frame-by-frame render loop for the
deterministic path. In the full pipeline it is driven by an
AnimationSpec (factory.core.contracts); factory.anim_planning is
responsible for producing that spec. For this milestone we expose a
lower-level `SceneBuilder` API directly (used by the demo) and the
frame/encode machinery that anim_planning integration will sit on top of.
"""

from __future__ import annotations

import math
import os
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont

from factory.anim_render.camera import Camera
from factory.anim_render.character_rig import CharacterRig, Pose


FrameHook = Callable[[Image.Image, float], None]  # (canvas, t) -> draws onto canvas in place


@dataclass
class RenderConfig:
    fps: int = 24
    out_width: int = 1280
    out_height: int = 720
    canvas_width: int = 1920
    canvas_height: int = 1080
    background: tuple = (247, 249, 252, 255)


class SceneRenderer:
    """Renders a sequence of frames by calling a user-supplied draw
    function for every frame, then encodes them to MP4 via ffmpeg.
    Kept deliberately generic (a callback per frame) so both the demo
    script and, later, the AnimationSpec-driven path can reuse it."""

    def __init__(self, config: Optional[RenderConfig] = None):
        self.config = config or RenderConfig()

    def _try_font(self, size: int) -> Optional[ImageFont.ImageFont]:
        for path in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return None

    def render(self, duration_s: float, draw_frame: Callable[[ImageDraw.ImageDraw, Image.Image, float], None],
               camera: Optional[Camera] = None, out_frames_dir: str = "./_frames") -> list[str]:
        cfg = self.config
        os.makedirs(out_frames_dir, exist_ok=True)
        n_frames = max(1, int(round(duration_s * cfg.fps)))
        paths = []
        for i in range(n_frames):
            t = i / cfg.fps
            canvas = Image.new("RGBA", (cfg.canvas_width, cfg.canvas_height), cfg.background)
            draw = ImageDraw.Draw(canvas, "RGBA")
            draw_frame(draw, canvas, t)
            if camera is not None:
                final = camera.apply(canvas, t, (cfg.out_width, cfg.out_height))
            else:
                final = canvas.resize((cfg.out_width, cfg.out_height), Image.LANCZOS)
            path = os.path.join(out_frames_dir, f"frame_{i:05d}.png")
            final.convert("RGB").save(path)
            paths.append(path)
        return paths

    def encode(self, frames_dir: str, out_path: str, audio_path: Optional[str] = None) -> str:
        cfg = self.config
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        cmd = [
            "ffmpeg", "-y",
            "-framerate", str(cfg.fps),
            "-i", os.path.join(frames_dir, "frame_%05d.png"),
        ]
        if audio_path and os.path.exists(audio_path):
            cmd += ["-i", audio_path, "-c:a", "aac", "-shortest"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", out_path]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed:\n{result.stderr[-2000:]}")
        return out_path
