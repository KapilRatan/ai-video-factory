"""Interprets an AnimationSpec generically and renders it -- this is what
makes the renderer topic-agnostic instead of the hand-authored demo scene.
Currently supports the PROCEDURAL_DIAGRAM/DATAFLOW/ALGORITHM template
produced by factory.anim_planning.spec_builder (a walking+pointing
character narrating a left-to-right concept flow). AI_CHARACTER_SCENE /
HYBRID_COMPOSITE interpretation is future work (needs asset_gen + AI
render adapters)."""

from __future__ import annotations

import os
from typing import Optional

from factory.anim_render.camera import Camera, CameraKeyframe
from factory.anim_render.character_rig import CharacterRig
from factory.anim_render.diagram_primitives import FlowDiagram
from factory.anim_render.renderer import RenderConfig, SceneRenderer
from factory.core.contracts import AnimationSpec


def _build_camera(spec: AnimationSpec) -> Camera:
    keyframes = []
    for cm in spec.camera_movements:
        keyframes.append(CameraKeyframe(t=cm.start_t, cx=cm.frm.get("cx", 900),
                                         cy=cm.frm.get("cy", 520), half_w=cm.frm.get("half_w", 850)))
        keyframes.append(CameraKeyframe(t=cm.end_t, cx=cm.to.get("cx", 900),
                                         cy=cm.to.get("cy", 520), half_w=cm.to.get("half_w", 850)))
    if not keyframes:
        keyframes = [CameraKeyframe(t=0.0, cx=900, cy=520, half_w=850),
                     CameraKeyframe(t=spec.duration_s, cx=900, cy=520, half_w=850)]
    return Camera(keyframes=keyframes, aspect_ratio=16 / 9)


def render_animation_spec(spec: AnimationSpec, character_id: str, title: str,
                           out_dir: str, ground_y: float = 640.0,
                           walk_start_x: float = 220.0, walk_end_x: float = 560.0,
                           diagram_origin_x: float = 760.0, diagram_origin_y: float = 520.0,
                           audio_path: Optional[str] = None) -> str:
    rig = CharacterRig(character_id)
    diagram_nodes = [o for o in spec.objects if o.type == "diagram_node"]
    concepts = [o.initial_state.get("label", o.object_id) for o in diagram_nodes]
    diagram = FlowDiagram(diagram_origin_x, diagram_origin_y, concepts) if concepts else None

    # object_id -> node lookup follows spec order (spec_builder names them step_0, step_1, ...)
    node_by_object_id = {n.node_id: n for n in (diagram.nodes if diagram else [])}

    walk_action = next((a for a in spec.actions if a.action == "walk_to"), None)
    walk_end_t = walk_action.end_t if walk_action else 0.0
    point_actions = sorted((a for a in spec.actions if a.action == "point_at"), key=lambda a: a.start_t)

    camera = _build_camera(spec)
    renderer = SceneRenderer(RenderConfig(fps=24, out_width=1280, out_height=720,
                                           canvas_width=1920, canvas_height=1080))

    def current_point_target(t: float):
        active = None
        for a in point_actions:
            if a.start_t <= t:
                active = a
        return active

    def draw_frame(draw, canvas, t: float) -> None:
        font_title = renderer._try_font(34)
        font_label = renderer._try_font(24)

        draw.line([(0, ground_y + 2), (canvas.width, ground_y + 2)], fill=(224, 228, 233, 255), width=3)
        if font_title:
            draw.text((60, 50), title, fill=(60, 64, 67, 255), font=font_title)

        active_highlight = None
        for ve in spec.visual_emphasis:
            if t >= ve.t:
                active_highlight = ve
        if diagram is not None:
            highlight = None
            if active_highlight is not None:
                highlight = {"node_id": active_highlight.target, "t_in": active_highlight.t, "pop_dur": 0.35}
            diagram.draw(draw, t, highlight=highlight, font_label=font_label, font_title=font_title)

        active_point = current_point_target(t)
        if t < walk_end_t:
            pose = rig.pose_walk(t, walk_start_x, walk_end_x, walk_end_t, ground_y, cadence_hz=1.7)
        elif active_point is not None:
            local_t = t - active_point.start_t
            target_node = node_by_object_id.get(active_point.target)
            if target_node is not None:
                target_dx = target_node.x - walk_end_x
                target_dy = target_node.y - (ground_y - 70)
            else:
                target_dx, target_dy = 200, -50
            dur = max(0.01, active_point.end_t - active_point.start_t)
            pose = rig.pose_point(local_t, dur, walk_end_x, ground_y, target_dx, target_dy)
        else:
            pose = rig.pose_idle(t, walk_end_x, ground_y)
        rig.draw(draw, pose)

    frames_dir = os.path.join(out_dir, "_frames")
    renderer.render(spec.duration_s, draw_frame, camera=camera, out_frames_dir=frames_dir)
    out_path = os.path.join(out_dir, f"{spec.scene_id}.mp4")
    renderer.encode(frames_dir, out_path, audio_path=audio_path)
    return out_path
