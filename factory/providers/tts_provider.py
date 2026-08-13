"""Pluggable TTS providers. Every provider returns a NarrationAudio with
duration measured from the actual produced audio file (via ffprobe) --
never from a text-length estimate. That's what factory.timeline and
factory.anim_planning are allowed to trust for sync.

ElevenLabsProvider is real production code against the documented
ElevenLabs API (including word-level timestamps via the
`with-timestamps` endpoint, which is why it's the recommended provider --
see ARCHITECTURE.md / README). It requires network + ELEVENLABS_API_KEY
and has NOT been exercised live in this sandbox (no network here) --
test it in Colab.

DevSilentTTSProvider is an explicit, clearly-labeled placeholder for
offline development only: it fabricates a silent audio track sized off a
words-per-minute heuristic. It exists so the rest of the pipeline
(timing, sync, rendering) is runnable and testable without any API key.
Do not use it for anything you intend to publish.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from abc import ABC, abstractmethod

from factory.core.contracts import NarrationAudio, WordTimestamp


def ffprobe_duration_s(path: str) -> float:
    """The single source of truth for 'measured duration' anywhere in the
    pipeline -- every provider's output audio must pass through this."""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"ffprobe could not read duration of {path}: {result.stderr}")
    return float(result.stdout.strip())


class TTSProvider(ABC):
    name: str

    @abstractmethod
    def synthesize(self, text: str, voice_id: str, scene_id: str, out_dir: str) -> NarrationAudio:
        ...


class ElevenLabsProvider(TTSProvider):
    """Real adapter against https://api.elevenlabs.io. Uses the
    with-timestamps endpoint so word_timestamps are the provider's actual
    alignment output, not a post-hoc estimate."""

    name = "elevenlabs"
    BASE_URL = "https://api.elevenlabs.io/v1/text-to-speech"

    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError("ElevenLabsProvider requires an API key (ELEVENLABS_API_KEY)")
        self.api_key = api_key

    def synthesize(self, text: str, voice_id: str, scene_id: str, out_dir: str) -> NarrationAudio:
        url = f"{self.BASE_URL}/{voice_id}/with-timestamps"
        body = json.dumps({
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "output_format": "mp3_44100_128",
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        import base64
        audio_bytes = base64.b64decode(payload["audio_base64"])
        os.makedirs(out_dir, exist_ok=True)
        file_path = os.path.join(out_dir, f"{scene_id}_narration.mp3")
        with open(file_path, "wb") as f:
            f.write(audio_bytes)

        # ElevenLabs returns character-level alignment; collapse to words.
        chars = payload.get("alignment", {}).get("characters", [])
        starts = payload.get("alignment", {}).get("character_start_times_seconds", [])
        ends = payload.get("alignment", {}).get("character_end_times_seconds", [])
        word_timestamps = _collapse_char_alignment_to_words(text, chars, starts, ends)

        duration = ffprobe_duration_s(file_path)
        return NarrationAudio(
            scene_id=scene_id, file_ref=file_path, duration_s_measured=duration,
            word_timestamps=word_timestamps, voice_id=voice_id, provider=self.name,
        )


def _collapse_char_alignment_to_words(text: str, chars: list[str], starts: list[float],
                                       ends: list[float]) -> list[WordTimestamp]:
    words: list[WordTimestamp] = []
    if not chars:
        return words
    cur_word = ""
    cur_start = None
    for ch, s, e in zip(chars, starts, ends):
        if ch.strip() == "":
            if cur_word:
                words.append(WordTimestamp(word=cur_word, start_s=cur_start, end_s=e))
                cur_word, cur_start = "", None
            continue
        if cur_start is None:
            cur_start = s
        cur_word += ch
    if cur_word and cur_start is not None:
        words.append(WordTimestamp(word=cur_word, start_s=cur_start, end_s=ends[-1]))
    return words


class DevSilentTTSProvider(TTSProvider):
    """OFFLINE DEV FALLBACK ONLY. Generates a silent audio track via
    ffmpeg's anullsrc, sized by a 150-wpm heuristic, then measures it back
    with ffprobe -- so downstream code exercises the real 'trust the
    measured file, not the estimate' path even though, in this fallback
    case only, the estimate and measurement necessarily agree because we
    generated the file from the estimate. Swap to ElevenLabsProvider for
    anything real."""

    name = "dev_silent"
    WORDS_PER_MINUTE = 150

    def synthesize(self, text: str, voice_id: str, scene_id: str, out_dir: str) -> NarrationAudio:
        word_count = max(1, len(text.split()))
        est_duration = max(1.0, word_count / self.WORDS_PER_MINUTE * 60.0)

        os.makedirs(out_dir, exist_ok=True)
        file_path = os.path.join(out_dir, f"{scene_id}_narration_SILENT_PLACEHOLDER.wav")
        cmd = [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", f"anullsrc=r=24000:cl=mono",
            "-t", f"{est_duration:.3f}",
            file_path,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg silent-track generation failed:\n{result.stderr[-1000:]}")

        measured = ffprobe_duration_s(file_path)  # the real mechanism -- always measure, never trust

        # even word timestamps are evenly distributed here as a placeholder;
        # a real provider (ElevenLabs) gives true per-word alignment instead.
        words = text.split()
        per_word = measured / max(1, len(words))
        word_timestamps = [
            WordTimestamp(word=w, start_s=i * per_word, end_s=(i + 1) * per_word)
            for i, w in enumerate(words)
        ]
        return NarrationAudio(
            scene_id=scene_id, file_ref=file_path, duration_s_measured=measured,
            word_timestamps=word_timestamps, voice_id=voice_id, provider=self.name,
        )
