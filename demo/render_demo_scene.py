"""Demo scene for Milestone 2: proves the procedural engine produces real
animation (walking character, pointing gesture, diagram highlight, camera
push-in) rather than static slides. No AI provider calls, no API keys.

Story (8s): a character walks in from the left, stops next to a small
neural-net diagram, raises an arm and points at the hidden layer, the
target node highlights and a label pops in, camera gently pushes in on
the highlighted node.

Run: PYTHONPATH=. python demo/render_demo_scene.py
Output: demo/output/ml_demo_scene.mp4 (+ a few sample frame PNGs for quick
visual inspection without downloading the video).
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from factory.anim_render.camera import Camera, CameraKeyframe  # noqa: E402
from factory.anim_render.character_rig import CharacterRig  # noqa: E402
from factory.anim_render.diagram_primitives import NeuralNetDiagram  # noqa: E402
from factory.anim_render.renderer import RenderConfig, SceneRenderer  # noqa: E402

DURATION_S = 8.0
GROUND_Y = 640
WALK_START_X = 250
WALK_END_X = 640
POINT_START_T = 3.2
POINT_DUR = 1.0
HIGHLIGHT_T_IN = 4.4

rig = CharacterRig("teacher_01")
diagram = NeuralNetDiagram(origin_x=780, origin_y=520, layer_sizes=[3, 4, 3, 2])
target_node = diagram.node("L1N1")  # a "hidden layer" node -- the point target

camera = Camera(
    keyframes=[
        CameraKeyframe(t=0.0, cx=800, cy=520, half_w=850),
        CameraKeyframe(t=4.4, cx=800, cy=520, half_w=850),
        CameraKeyframe(t=5.4, cx=target_node.x - 30, cy=target_node.y, half_w=420),
        CameraKeyframe(t=DURATION_S, cx=target_node.x - 30, cy=target_node.y, half_w=420),
    ],
    aspect_ratio=16 / 9,
)


def draw_frame(draw, canvas, t: float) -> None:
    font_label = renderer._try_font(26)
    font_title = renderer._try_font(34)

    # ground line (simple environment cue -- not meant to be the final
    # "environment" system, just enough context for this demo)
    draw.line([(0, GROUND_Y + 2), (canvas.width, GROUND_Y + 2)], fill=(224, 228, 233, 255), width=3)

    if font_title:
        draw.text((60, 50), "Hidden Layer Activation", fill=(60, 64, 67, 255), font=font_title)

    diagram.draw(draw, t, highlight={
        "node_id": target_node.node_id,
        "t_in": HIGHLIGHT_T_IN,
        "t_out": DURATION_S,
        "label": "Hidden unit activates",
        "pop_dur": 0.35,
    }, font=font_label)

    if t < POINT_START_T:
        pose = rig.pose_walk(t, WALK_START_X, WALK_END_X, POINT_START_T, GROUND_Y, cadence_hz=1.7)
    else:
        local_t = t - POINT_START_T
        target_dx = target_node.x - WALK_END_X
        target_dy = target_node.y - (GROUND_Y - 70)
        pose = rig.pose_point(local_t, POINT_DUR, WALK_END_X, GROUND_Y, target_dx, target_dy)

    rig.draw(draw, pose)


renderer = SceneRenderer(RenderConfig(fps=24, out_width=1280, out_height=720,
                                       canvas_width=1920, canvas_height=1080))


def main() -> None:
    out_dir = os.path.join(os.path.dirname(__file__), "output")
    frames_dir = os.path.join(out_dir, "_frames")
    os.makedirs(out_dir, exist_ok=True)

    print(f"Rendering {DURATION_S}s at {renderer.config.fps}fps "
          f"({int(DURATION_S * renderer.config.fps)} frames)...")
    renderer.render(DURATION_S, draw_frame, camera=camera, out_frames_dir=frames_dir)

    # save a few sample frames for quick visual proof without opening the video
    import shutil
    for i, label in [(0, "walk_start"), (60, "walk_mid"), (100, "pointing"), (140, "highlighted_zoomed")]:
        src = os.path.join(frames_dir, f"frame_{i:05d}.png")
        if os.path.exists(src):
            shutil.copy(src, os.path.join(out_dir, f"sample_{label}.png"))

    print("Encoding MP4...")
    out_path = renderer.encode(frames_dir, os.path.join(out_dir, "ml_demo_scene.mp4"))
    print(f"Done: {out_path}")


if __name__ == "__main__":
    main()
