# AI Video Factory

Modular, provider-pluggable pipeline for generating full educational YouTube
videos (real animated scenes, not slideshows) from a topic. See
`ARCHITECTURE.md` for the full design.

## Status

**Milestone 1:** core contracts, SQLite storage layer, resumable job queue.
Verified via `tests/test_smoke_core.py`.

**Milestone 2 (this commit):** procedural animation engine
(`factory/anim_render`) — rigged 2D character (forward-kinematics skeleton,
action library: walk/point/idle), diagram primitives (node graphs, edges,
highlight/glow, pop-in labels), camera (pan/zoom via viewport crop), frame
renderer + ffmpeg MP4 encoding. No AI provider calls, no API keys needed.

Run the proof-of-concept scene yourself:

```bash
pip install -r requirements.txt   # pillow, numpy, opencv-python, pydantic
PYTHONPATH=. python demo/render_demo_scene.py
```

**Milestone 3 (this commit):** the Animation Planning Engine
(`factory/anim_planning`) — converts a `SceneVisualBrief` + measured
narration duration into a full deterministic `AnimationSpec` — plus a
generic `AnimationSpec` interpreter in `factory/anim_render` (no more
hand-authored per-topic scene code) and a pluggable TTS layer
(`factory/tts` + `factory/providers/tts_provider.py`) with a real
ElevenLabs adapter and an offline dev fallback.

Run the full pipeline demo (brief -> measured-duration narration ->
planned AnimationSpec -> rendered scene with audio):

```bash
PYTHONPATH=. python demo/render_pipeline_demo.py
```

Produces `demo/output/scene_cv_pipeline.mp4` (24s, matches the measured
narration duration exactly, video+audio muxed). Edit `TOPIC`/`CONCEPTS`/
`NARRATION_TEXT` at the top of that file to see a different scene —
nothing about the timing, camera, or layout is hardcoded per-topic.

**Using real narration instead of the silent placeholder:**
```python
import os
os.environ["FACTORY_TTS_PROVIDER"] = "elevenlabs"
os.environ["ELEVENLABS_API_KEY"] = "..."
```
The `ElevenLabsProvider` adapter is real, production code (not a mock) —
it just hasn't been exercised live in this sandbox, which has no network
access. Test it in Colab.

## Setup — Google Colab

```python
!git clone https://github.com/<your-username>/ai-video-factory.git
%cd ai-video-factory
!pip install -r requirements.txt

from google.colab import drive
drive.mount('/content/drive')

import os
os.environ["FACTORY_DATA_DIR"] = "/content/drive/MyDrive/ai-video-factory-data"
os.environ["FACTORY_DB_PATH"] = "/content/drive/MyDrive/ai-video-factory-data/factory.sqlite3"
# Set provider keys as you add them:
# os.environ["ELEVENLABS_API_KEY"] = "..."
# os.environ["OPENAI_API_KEY"] = "..."

!python tests/test_smoke_core.py
```

Pointing `FACTORY_DATA_DIR`/`FACTORY_DB_PATH` at a mounted Drive folder is
what makes a Colab disconnect non-fatal: job state and generated assets
persist, and re-running your pipeline cell calls `run_until_done()` again,
which resumes instead of restarting.

## Setup — local

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python tests/test_smoke_core.py
```

## Repo layout

See `ARCHITECTURE.md` section 2 for what each `factory/<module>/` package
owns. Short version: `core` = shared contracts/config/events (read this
first — `core/contracts.py` is the schema every other module speaks),
`storage` = SQLite project/asset/cache store, `jobs` = resumable DAG
executor. Everything else is a currently-empty package waiting for the
next milestones per the phased build order in `ARCHITECTURE.md` section 6.

## Next milestone

`factory/content_intel` — LLM-driven topic -> lesson plan -> script ->
per-scene `SceneVisualBrief`s (needs an LLM API key: OpenAI or Anthropic).
This is what replaces the hand-written `NARRATION_TEXT`/`CONCEPTS` at the
top of the demo script with "type a topic, get N scenes automatically" —
the last piece needed before a single `topic in -> full video out` run.
