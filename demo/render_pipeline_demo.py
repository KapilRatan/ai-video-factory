"""Milestone 3 demo: proves the full chain works for an ARBITRARY topic,
not a hand-authored scene -- SceneVisualBrief -> measured-duration TTS ->
AnimationSpec (anim_planning) -> rendered MP4 with audio (anim_render).

Change TOPIC/CONCEPTS below and re-run to get a different scene -- nothing
about the character walk/point timing, camera moves, or diagram layout is
hardcoded per-topic; it's all derived from the brief + measured duration.

Uses the DevSilentTTSProvider fallback (no network in this sandbox / no
API key) -- swap FACTORY_TTS_PROVIDER=elevenlabs + ELEVENLABS_API_KEY in
Colab for real narration. See factory/providers/tts_provider.py.

Run: PYTHONPATH=. python demo/render_pipeline_demo.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from factory.anim_planning.spec_builder import build_animation_spec  # noqa: E402
from factory.anim_render.spec_interpreter import render_animation_spec  # noqa: E402
from factory.core.contracts import AnimationStrategy, SceneVisualBrief  # noqa: E402
from factory.tts.service import synthesize_narration  # noqa: E402

PROJECT_ID = "demo_proj_cv_intro"
SCENE_ID = "scene_cv_pipeline"
TITLE = "How Computer Vision Sees an Image"
NARRATION_TEXT = (
    "A computer vision system does not see a picture the way we do. "
    "First, the raw image is captured as a grid of pixel values. "
    "Next, convolution filters extract simple features like edges and textures. "
    "Then deeper layers combine those features into shapes and object parts. "
    "Finally, the model produces a prediction, such as identifying a cat in the photo."
)
CONCEPTS = ["Raw Pixels", "Edge Features", "Object Parts", "Prediction"]


def main() -> None:
    brief = SceneVisualBrief(
        scene_id=SCENE_ID,
        animation_strategy=AnimationStrategy.PROCEDURAL_DATAFLOW,
        subject_type="computer_vision_pipeline",
        required_diagrams=CONCEPTS,
        environment=None,
        emphasis_points=CONCEPTS,
    )

    print("Synthesizing narration (measuring real duration, not estimating)...")
    narration = synthesize_narration(
        project_id=PROJECT_ID, scene_id=SCENE_ID, text=NARRATION_TEXT,
        voice_id="demo-voice",
    )
    print(f"  provider={narration.provider} measured_duration_s={narration.duration_s_measured:.2f}")
    if narration.provider == "dev_silent":
        print("  NOTE: dev_silent provider -> placeholder SILENT audio track. "
              "The duration value itself is still a real ffprobe measurement "
              "of the produced file, which is the mechanism that matters here.")

    print("Building AnimationSpec from brief + measured duration (anim_planning)...")
    spec = build_animation_spec(brief, character_id="narrator_01",
                                 measured_duration_s=narration.duration_s_measured, seed=42)
    print(f"  scene_id={spec.scene_id} duration_s={spec.duration_s:.2f} "
          f"nodes={len(spec.objects)} actions={len(spec.actions)} "
          f"camera_keyframes={len(spec.camera_movements)}")

    out_dir = os.path.join(os.path.dirname(__file__), "output")
    print("Rendering scene from AnimationSpec (anim_render.spec_interpreter)...")
    out_path = render_animation_spec(
        spec, character_id="narrator_01", title=TITLE, out_dir=out_dir,
        audio_path=narration.file_ref,
    )
    print(f"Done: {out_path}")

    import shutil
    frames_dir = os.path.join(out_dir, "_frames")
    n_frames = len(os.listdir(frames_dir))
    for frac, label in [(0.05, "walk"), (0.35, "step1"), (0.6, "step2"), (0.9, "step_last")]:
        idx = min(n_frames - 1, int(n_frames * frac))
        src = os.path.join(frames_dir, f"frame_{idx:05d}.png")
        if os.path.exists(src):
            shutil.copy(src, os.path.join(out_dir, f"pipeline_sample_{label}.png"))


if __name__ == "__main__":
    main()
