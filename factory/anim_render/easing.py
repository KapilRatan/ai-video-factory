"""Keyframe interpolation. Every procedural animation in this module is
driven by explicit keyframes + an easing function -- deterministic and
reproducible, which is the whole point of the procedural path (see
ARCHITECTURE.md section 1)."""

from __future__ import annotations

import math


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def linear(t: float) -> float:
    return clamp01(t)


def ease_in_out(t: float) -> float:
    t = clamp01(t)
    return t * t * (3 - 2 * t)  # smoothstep


def ease_out_back(t: float) -> float:
    """Slight overshoot -- useful for 'pop in' emphasis (labels, highlights)."""
    t = clamp01(t)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def interp_keyframes(keyframes: list[tuple[float, float]], t: float,
                      ease=ease_in_out) -> float:
    """keyframes: sorted list of (time_s, value). Clamps outside range,
    eases between the two bracketing keyframes inside it."""
    if not keyframes:
        return 0.0
    if t <= keyframes[0][0]:
        return keyframes[0][1]
    if t >= keyframes[-1][0]:
        return keyframes[-1][1]
    for (t0, v0), (t1, v1) in zip(keyframes, keyframes[1:]):
        if t0 <= t <= t1:
            local_t = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            return lerp(v0, v1, ease(local_t))
    return keyframes[-1][1]
