"""Procedural 2D character rig.

A character is a skeleton of joint angles animated over time by an
*action library* (walk_cycle, point_at, idle, talk) rather than per-frame
AI generation. This is what lets the same character walk/point/gesture
across scenes deterministically and cheaply, and it's what the AI-generated
path (factory.providers video adapters) falls back to compositing onto if
you want an AI-drawn character sheet with procedural motion instead of
full text-to-video per scene (see ARCHITECTURE.md, anim_render section).

Rendering uses Pillow (no SVG/cairosvg dependency -- keeps the offline/
Colab-CPU story simple).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from PIL import ImageDraw

from factory.anim_render.easing import ease_in_out, interp_keyframes


@dataclass
class RigProportions:
    torso_h: float = 70.0
    neck: float = 8.0
    head_r: float = 20.0
    upper_arm: float = 32.0
    lower_arm: float = 28.0
    upper_leg: float = 38.0
    lower_leg: float = 38.0
    shoulder_w: float = 26.0
    hip_w: float = 18.0
    limb_width: float = 12.0


@dataclass
class CharacterStyle:
    skin: tuple = (247, 200, 168, 255)
    shirt: tuple = (66, 133, 244, 255)
    pants: tuple = (55, 71, 79, 255)
    outline: tuple = (33, 33, 33, 255)


@dataclass
class Pose:
    """All angles in degrees, 0 = limb hanging straight down (arms) or
    straight down from hip (legs). Positive = forward swing."""
    hip_x: float = 0.0
    hip_y: float = 0.0
    shoulder_l: float = 0.0
    elbow_l: float = 15.0
    shoulder_r: float = 0.0
    elbow_r: float = 15.0
    hip_l: float = 0.0
    knee_l: float = 0.0
    hip_r: float = 0.0
    knee_r: float = 0.0
    head_tilt: float = 0.0
    torso_lean: float = 0.0


def _rot(length: float, angle_deg: float) -> tuple[float, float]:
    a = math.radians(angle_deg)
    return length * math.sin(a), length * math.cos(a)


class CharacterRig:
    def __init__(self, character_id: str, proportions: Optional[RigProportions] = None,
                 style: Optional[CharacterStyle] = None):
        self.character_id = character_id
        self.proportions = proportions or RigProportions()
        self.style = style or CharacterStyle()

    # -- action library ---------------------------------------------------
    # Each action returns a Pose for a given local time t in [0, duration_s],
    # anchored at root (world_x, world_y) which the timeline/actions module
    # sets from the AnimationSpec's ActionEvents.

    def pose_idle(self, t: float, world_x: float, world_y: float) -> Pose:
        bob = 2.0 * math.sin(t * 2.0)
        sway = 4.0 * math.sin(t * 1.3)
        return Pose(hip_x=world_x, hip_y=world_y + bob,
                    shoulder_l=sway * 0.3, shoulder_r=-sway * 0.3,
                    head_tilt=sway * 0.4)

    def pose_walk(self, t: float, world_x_start: float, world_x_end: float,
                   duration_s: float, ground_y: float, cadence_hz: float = 1.6) -> Pose:
        progress = 0.0 if duration_s <= 0 else min(1.0, t / duration_s)
        world_x = world_x_start + (world_x_end - world_x_start) * ease_in_out(progress)
        phase = t * 2 * math.pi * cadence_hz
        stride = 35.0
        lift = 14.0
        hip_l = stride * math.sin(phase)
        hip_r = stride * math.sin(phase + math.pi)
        knee_l = max(0.0, -lift * math.sin(phase)) if math.sin(phase) < 0 else 4.0
        knee_r = max(0.0, -lift * math.sin(phase + math.pi)) if math.sin(phase + math.pi) < 0 else 4.0
        bob = abs(6.0 * math.sin(phase * 2))
        return Pose(
            hip_x=world_x, hip_y=ground_y - bob,
            shoulder_l=-hip_r * 0.6, elbow_l=20.0,
            shoulder_r=-hip_l * 0.6, elbow_r=20.0,
            hip_l=hip_l, knee_l=knee_l, hip_r=hip_r, knee_r=knee_r,
            torso_lean=3.0,
        )

    def pose_point(self, t: float, duration_s: float, world_x: float, world_y: float,
                    target_dx: float, target_dy: float) -> Pose:
        """Right arm extends toward (target_dx, target_dy) relative to shoulder."""
        progress = ease_in_out(0.0 if duration_s <= 0 else min(1.0, t / duration_s))
        target_angle = math.degrees(math.atan2(target_dx, -target_dy))
        shoulder_r = interp_keyframes([(0.0, 0.0), (duration_s, target_angle)], t)
        elbow_r = interp_keyframes([(0.0, 15.0), (duration_s, 4.0)], t)
        return Pose(hip_x=world_x, hip_y=world_y,
                    shoulder_r=shoulder_r, elbow_r=elbow_r,
                    shoulder_l=-8.0, elbow_l=15.0,
                    head_tilt=-target_angle * 0.15 * progress,
                    torso_lean=target_angle * 0.05 * progress)

    # -- forward kinematics + drawing --------------------------------------

    def joint_positions(self, pose: Pose) -> dict[str, tuple[float, float]]:
        p = self.proportions
        hip = (pose.hip_x, pose.hip_y)
        shoulder_center = (hip[0] + math.sin(math.radians(pose.torso_lean)) * p.torso_h,
                            hip[1] - math.cos(math.radians(pose.torso_lean)) * p.torso_h)
        neck = (shoulder_center[0] + math.sin(math.radians(pose.torso_lean)) * p.neck,
                shoulder_center[1] - math.cos(math.radians(pose.torso_lean)) * p.neck)
        head = (neck[0] + math.sin(math.radians(pose.head_tilt)) * (p.head_r * 0.5),
                neck[1] - p.head_r - math.cos(math.radians(pose.head_tilt)) * (p.head_r * 0.3))

        shoulder_l = (shoulder_center[0] - p.shoulder_w / 2, shoulder_center[1] + 4)
        shoulder_r = (shoulder_center[0] + p.shoulder_w / 2, shoulder_center[1] + 4)
        dx, dy = _rot(p.upper_arm, pose.shoulder_l)
        elbow_l = (shoulder_l[0] + dx, shoulder_l[1] + dy)
        dx, dy = _rot(p.lower_arm, pose.shoulder_l + pose.elbow_l)
        hand_l = (elbow_l[0] + dx, elbow_l[1] + dy)

        dx, dy = _rot(p.upper_arm, pose.shoulder_r)
        elbow_r = (shoulder_r[0] + dx, shoulder_r[1] + dy)
        dx, dy = _rot(p.lower_arm, pose.shoulder_r + pose.elbow_r)
        hand_r = (elbow_r[0] + dx, elbow_r[1] + dy)

        hip_l = (hip[0] - p.hip_w / 2, hip[1])
        hip_r = (hip[0] + p.hip_w / 2, hip[1])
        dx, dy = _rot(p.upper_leg, pose.hip_l)
        knee_l = (hip_l[0] + dx, hip_l[1] + dy)
        dx, dy = _rot(p.lower_leg, pose.hip_l + pose.knee_l)
        foot_l = (knee_l[0] + dx, knee_l[1] + dy)

        dx, dy = _rot(p.upper_leg, pose.hip_r)
        knee_r = (hip_r[0] + dx, hip_r[1] + dy)
        dx, dy = _rot(p.lower_leg, pose.hip_r + pose.knee_r)
        foot_r = (knee_r[0] + dx, knee_r[1] + dy)

        return dict(hip=hip, shoulder_center=shoulder_center, neck=neck, head=head,
                    shoulder_l=shoulder_l, elbow_l=elbow_l, hand_l=hand_l,
                    shoulder_r=shoulder_r, elbow_r=elbow_r, hand_r=hand_r,
                    hip_l=hip_l, knee_l=knee_l, foot_l=foot_l,
                    hip_r=hip_r, knee_r=knee_r, foot_r=foot_r)

    def draw(self, draw: ImageDraw.ImageDraw, pose: Pose) -> None:
        j = self.joint_positions(pose)
        p, s = self.proportions, self.style
        lw = p.limb_width

        def limb(a, b, width=lw, color=s.shirt):
            draw.line([a, b], fill=color, width=int(width))
            r = width / 2
            draw.ellipse([a[0] - r, a[1] - r, a[0] + r, a[1] + r], fill=color)
            draw.ellipse([b[0] - r, b[1] - r, b[0] + r, b[1] + r], fill=color)

        # back limbs first (left side, drawn slightly behind)
        limb(j["hip_l"], j["knee_l"], p.limb_width, s.pants)
        limb(j["knee_l"], j["foot_l"], p.limb_width * 0.85, s.pants)
        limb(j["shoulder_l"], j["elbow_l"], p.limb_width * 0.8, s.shirt)
        limb(j["elbow_l"], j["hand_l"], p.limb_width * 0.7, s.skin)

        # torso
        torso_pts = [
            (j["shoulder_center"][0] - p.shoulder_w / 2, j["shoulder_center"][1]),
            (j["shoulder_center"][0] + p.shoulder_w / 2, j["shoulder_center"][1]),
            (j["hip"][0] + p.hip_w / 2, j["hip"][1]),
            (j["hip"][0] - p.hip_w / 2, j["hip"][1]),
        ]
        draw.polygon(torso_pts, fill=s.shirt, outline=s.outline)

        # front limbs (right side)
        limb(j["hip_r"], j["knee_r"], p.limb_width, s.pants)
        limb(j["knee_r"], j["foot_r"], p.limb_width * 0.85, s.pants)
        limb(j["shoulder_r"], j["elbow_r"], p.limb_width * 0.8, s.shirt)
        limb(j["elbow_r"], j["hand_r"], p.limb_width * 0.7, s.skin)

        # head
        hx, hy = j["head"]
        r = p.head_r
        draw.ellipse([hx - r, hy - r, hx + r, hy + r], fill=s.skin, outline=s.outline, width=2)
        # simple face (two eyes + smile), gives it life without needing AI art
        draw.ellipse([hx - r * 0.4 - 3, hy - 2, hx - r * 0.4 + 3, hy + 4], fill=s.outline)
        draw.ellipse([hx + r * 0.4 - 3, hy - 2, hx + r * 0.4 + 3, hy + 4], fill=s.outline)
        draw.arc([hx - r * 0.5, hy + 2, hx + r * 0.5, hy + r * 0.9], 20, 160, fill=s.outline, width=2)
