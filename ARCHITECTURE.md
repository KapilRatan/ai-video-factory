# AI YouTube Video Factory — Technical Architecture

Target runtime: local dev + Google Colab (CPU/GPU runtime; TPU not used for generation) + future production GPU workers.
Language: Python 3.11 end-to-end (backend, pipeline, rendering). Dashboard: lightweight web UI served by the same backend (FastAPI + HTMX/React build), so it runs unmodified in Colab via a tunnel (ngrok/cloudflared) or locally.

## 1. Guiding split (from spec)

- **Deterministic/procedural engine** — owns anything where correctness matters: text, equations, diagrams, charts, geometry, subtitle timing, camera math, timeline composition, audio alignment, export. No AI call, no randomness, fully reproducible from the Animation Spec.
- **AI-generation engine** — owns creative visual content: character/environment art, AI-animated clips, voice synthesis. Always provider-pluggable, always called through an adapter interface, never hard-coded to one vendor.
- Every scene is rendered by **one or more layers**, mixed by the Timeline Composition module: a scene can be 100% procedural (e.g. an algorithm walkthrough), 100% AI-generated (e.g. a character-driven analogy), or a composite (AI-generated character rendered as a sprite sequence, composited over a procedurally-animated diagram).

## 2. Module boundaries

Each module is a separate Python package with an explicit `contracts.py` (Pydantic models = the schema) and no imports from unrelated modules — only from `core/contracts` and `core/events`.

```
factory/
  core/            # shared contracts, event bus, config, logging
  content_intel/   # topic -> lesson plan -> script -> scene breakdown
  visual_intel/    # per-scene: choose animation strategy + draft semantic spec
  asset_gen/       # character/environment/asset generation + consistency
  anim_planning/   # semantic spec -> deterministic Animation Spec (JSON)
  anim_render/     # Animation Spec -> rendered scene (procedural + AI layers)
  tts/             # narration synthesis, provider-pluggable
  audio_align/     # measured duration, phoneme/word timestamps, sync points
  timeline/        # scene assembly, transitions, global timing recalculation
  qa/              # automated quality gates
  export/          # MP4/SRT/VTT/thumbnail/metadata/Shorts packaging
  storage/         # asset store, project store, cache, versioning
  jobs/            # orchestration, queue, resumability, retries
  dashboard/       # FastAPI app + UI
  providers/       # pluggable adapters (TTS, image, video, LLM)
```

### Module responsibilities & contracts (abridged)

**content_intel**
- In: `ProjectConfig {topic, audience, duration_target, language, voice_id, visual_style}`
- Out: `LessonPlan {learning_objectives[], outline[]}` → `Script {scenes: ScriptScene[]}`
- `ScriptScene {scene_id, narration_text, learning_goal, key_concepts[], suggested_duration_s}`

**visual_intel**
- In: `ScriptScene`
- Out: `SceneVisualBrief {scene_id, animation_strategy: enum, subject_type, required_characters[], required_diagrams[], environment, emphasis_points[]}`
- `animation_strategy` enum: `PROCEDURAL_DIAGRAM | PROCEDURAL_EQUATION | PROCEDURAL_ALGORITHM | PROCEDURAL_DATAFLOW | AI_CHARACTER_SCENE | AI_ENVIRONMENT_SCENE | HYBRID_COMPOSITE`. Chosen by an LLM classifier constrained to this enum + few-shot examples per your spec's category list (math, algorithm, ML, networking, science, analogy, history).

**asset_gen**
- Owns the **Character Identity Registry**: `CharacterIdentity {character_id, name, description, style_locks: {palette, proportions, clothing, art_style_ref_ids[]}, reference_images[]}`.
- Every AI image/video call for a character passes `character_id` and the adapter is required to condition on the stored `reference_images` (IP-Adapter / image-to-image / seed-locking / ControlNet reference, depending on provider) — this is the mechanism enforcing cross-scene consistency, not a prompt string alone.
- Out: `AssetBundle {asset_id, type, file_ref, character_id?, version}`

**anim_planning** (the "Animation Planning Engine" from your spec)
- In: `SceneVisualBrief` + `AssetBundle[]`
- Out: `AnimationSpec` — the deterministic, machine-readable, regenerable contract. Minimum fields (mirrors your list 1:1):
```json
{
  "scene_id": "s03",
  "characters": [{"character_id": "teacher_01", "initial_pose": "standing_left", "final_pose": "pointing_right"}],
  "objects": [{"object_id": "node_graph", "type": "diagram", "initial_state": {...}, "final_state": {...}}],
  "environment": {"id": "classroom_v1", "camera_start": {...}, "camera_end": {...}},
  "object_relationships": [{"a": "teacher_01", "b": "node_graph", "relation": "points_at"}],
  "actions": [{"actor": "teacher_01", "action": "walk_to", "target": "whiteboard", "start_t": 0.0, "end_t": 1.2}],
  "movements": [...],
  "expressions": [{"actor": "teacher_01", "expression": "curious", "start_t": 0.0, "end_t": 2.0}],
  "camera_movements": [{"type": "pan", "start_t": 0, "end_t": 3, "from": {...}, "to": {...}}],
  "duration_s": 8.4,
  "sequencing": [{"step": 1, "start_t": 0}, {"step": 2, "start_t": 2.1}],
  "narration_sync_points": [{"word_index": 12, "t": 2.1, "event": "point_at_node"}],
  "transitions": {"in": "cut", "out": "match_cut"},
  "visual_emphasis": [{"target": "node_graph", "t": 3.0, "type": "highlight"}],
  "labels": [{"text": "Input Layer", "anchor": "node_graph.top", "t_in": 3.0, "t_out": 5.0}],
  "safe_areas": {"16:9": {...}, "9:16": {...}},
  "asset_dependencies": ["teacher_01", "node_graph_template_v2"],
  "continuity": {"character_state_carry_in": {"teacher_01": "standing_left"}, "must_match_prev_scene": true}
}
```
- This spec is versioned and hashed; regeneration re-derives it deterministically from the same brief+assets+seed unless the creator explicitly edits it.

**anim_render**
- In: `AnimationSpec`
- Dispatches per-element to either the **procedural renderer** (custom Python animation engine: scene graph + keyframe interpolation + SVG/Cairo/Skia drawing → frame sequence, used for diagrams/equations/charts/geometry/labels/camera math) or an **AI render adapter** (per `providers/`) for character/environment layers, then composites layers per-frame (alpha compositing, z-order from the spec) via Pillow/OpenCV, and encodes with ffmpeg.
- Character animation strategy for the procedural path: rigged 2D skeletons (bone hierarchy + IK for limbs) driven by an **action library** (walk, point, gesture, idle, talk-viseme-driven mouth shapes) — this is what lets "the same character" walk/point/gesture without re-generating art per frame; the AI-generated reference art is rigged once per character and reused.
- For AI_CHARACTER_SCENE strategy: calls a video-gen provider (e.g. Runway/Kling/Pika via Replicate/fal.ai) with the character reference + AnimationSpec-derived motion prompt; falls back to rigged-sprite animation of an AI-generated character sheet if a full text-to-video call is unavailable/too costly — chosen per project cost/quality setting, not hard-coded.

**tts**
- In: narration text + voice_id + language
- Out: `NarrationAudio {file_ref, duration_s_measured, word_timestamps[]}` via provider adapter (ElevenLabs/OpenAI TTS/Azure/local Piper as a no-network fallback for Colab-without-keys dev mode).
- `duration_s_measured` is the *only* value anim_planning/timeline trust for timing — never the LLM's estimate.

**audio_align**
- Forced-alignment / provider word timestamps → `narration_sync_points` feeding back into `AnimationSpec` (re-run only for the changed scene).

**timeline**
- Assembles scenes in order, applies transitions, and on any scene edit recomputes only the affected downstream offsets (cumulative-time cache invalidation keyed by scene_id + a `locked` flag scenes past which recompute doesn't cascade).

**qa** — one checker per gate you listed, each returns `QAResult {gate, pass, severity, detail}`; a scene/project can't export while any `blocking` severity gate fails. Includes: narration/visual semantic match (embedding similarity between narration and a VLM-generated description of the rendered scene), animation "aliveness" score (rejects near-static frames — directly enforces "not a slideshow"), character consistency (embedding distance between character crops across scenes), continuity, text overflow/safe-area (deterministic geometry check), subtitle timing, audio clipping (waveform analysis), duration variance, repetition (frame-hash diversity), and structure/conclusion checks (LLM rubric).

**export** — muxes final MP4 (16:9 + 9:16 variants), SRT/VTT from word timestamps, thumbnail (best-frame selection + text overlay), title/description/tags/chapters (LLM from script+outline), Shorts (auto-selected high-emphasis scene(s) reframed to 9:16 with regenerated safe-area layout, not just cropped), and a `ProjectManifest` (every asset id/version/hash used, for full reproducibility).

**storage** — content-addressed asset store (hash → file) + project store (Postgres/SQLite) + a simple LRU/disk cache for AI-generation results keyed by (provider, prompt-hash, character_id, seed) so identical regenerate calls don't re-spend API budget.

**jobs** — DAG-based orchestrator (Celery+Redis in production; a simple SQLite-backed queue for Colab/local dev, same interface) where every node is one of: script-gen, brief-gen, asset-gen, anim-plan, anim-render, tts, align, compose, qa, export — each idempotent and checkpointed, so a Colab disconnect resumes from the last completed node instead of restarting the project.

## 3. Regeneration & locking

Every entity (`Script`, `SceneVisualBrief`, `AnimationSpec`, `AssetBundle`, `NarrationAudio`, rendered scene) is versioned. Regeneration is scoped to exactly what your spec lists (full scene / animation-only / character-only / environment-only / visual-assets-only / narration-only / script-only) by re-running only that module and its downstream-dependent modules per the DAG edges above — e.g. narration-only regen re-runs tts → audio_align → timeline-recalc → qa(subtitle/audio gates), and does *not* touch anim_render unless duration changed enough to break sync tolerance. `locked=true` scenes are excluded from any upstream regeneration and from downstream time-recalculation cascades unless the creator explicitly unlocks them.

## 4. Colab-specific deployment notes

- Procedural renderer, jobs queue, storage, dashboard backend: all pure Python/CPU, run fine in any Colab runtime (TPU runtime included — TPU just goes unused).
- AI-generation: call hosted APIs over HTTPS (works on any Colab runtime with internet, no local model weights, no CUDA/XLA compatibility issues). If you want zero external API cost, a GPU (not TPU) runtime + local SDXL/AnimateDiff/Piper-TTS is the fallback path — the provider interface supports this as just another adapter, but T4 in Colab free tier will be slow for character-consistent multi-scene video generation.
- Dashboard exposed via `ngrok`/`cloudflared` tunnel from the Colab notebook, or run the backend locally against Colab only as a GPU worker (recommended for anything beyond quick experiments — Colab sessions are ephemeral, and job resumability is what protects you from disconnects either way).

## 5. Testing strategy

Unit tests per module against the Pydantic contracts (no network). Golden-file tests for the procedural renderer (deterministic frame hashes). Contract tests for each provider adapter against recorded fixtures (VCR-style cassettes) so CI runs without live API calls, plus a separate manual "live smoke test" suite gated behind real keys.

## 6. Phased build order

1. `core` contracts + event bus + `storage` + `jobs` skeleton (runs, does nothing yet, fully testable).
2. `content_intel` (LLM-backed script gen) — first end-to-end text pipeline.
3. Procedural `anim_render` engine (rigged 2D characters, diagram/chart primitives, camera, compositor, ffmpeg export) — this is the piece that proves "real animation, not slideshow" without needing any AI provider yet.
4. `anim_planning` connecting `visual_intel` briefs to the renderer via `AnimationSpec`.
5. `tts` + `audio_align` (real duration sync).
6. `timeline` + `export` (first fully-exported YouTube package, procedural-only).
7. `asset_gen` + AI render adapters (character art/video providers) + consistency QA — upgrades scenes from procedural-only to hybrid/AI.
8. Remaining `qa` gates, `dashboard` UI, Shorts pipeline, locking/regeneration UX.

This order keeps the system runnable and demoable at every step, per your requirement — step 3 alone already produces genuine animated output.
