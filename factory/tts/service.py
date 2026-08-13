"""TTS orchestration. This is the only thing other modules call -- they
never touch a provider directly, so swapping ElevenLabs for Azure/OpenAI
later doesn't ripple outward (ARCHITECTURE.md pluggable-provider rule)."""

from __future__ import annotations

import hashlib
import os

from factory.core.config import settings
from factory.core.contracts import NarrationAudio
from factory.providers.tts_provider import DevSilentTTSProvider, ElevenLabsProvider, TTSProvider
from factory.storage.db import storage


def _select_provider(name: str | None = None) -> TTSProvider:
    provider_name = name or os.environ.get("FACTORY_TTS_PROVIDER", "").strip()
    if provider_name == "elevenlabs" or (not provider_name and settings.elevenlabs_api_key):
        return ElevenLabsProvider(settings.elevenlabs_api_key)
    if provider_name == "dev_silent" or not provider_name:
        return DevSilentTTSProvider()
    raise ValueError(f"Unknown TTS provider: {provider_name!r}")


def synthesize_narration(project_id: str, scene_id: str, text: str, voice_id: str,
                          provider_name: str | None = None) -> NarrationAudio:
    provider = _select_provider(provider_name)
    cache_key = "tts:" + hashlib.sha256(
        f"{provider.name}|{voice_id}|{text}".encode("utf-8")
    ).hexdigest()[:24]

    cached = storage.cache_get(cache_key)
    out_dir = os.path.join(settings.data_dir, "renders", project_id, "audio")
    if cached and os.path.exists(cached["file_ref"]):
        meta = cached["metadata"]
        return NarrationAudio(**meta)

    narration = provider.synthesize(text=text, voice_id=voice_id, scene_id=scene_id, out_dir=out_dir)
    storage.cache_put(cache_key, narration.file_ref, metadata=narration.model_dump())
    storage.save(project_id, "NarrationAudio", scene_id, narration)
    return narration
