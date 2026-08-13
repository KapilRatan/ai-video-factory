"""Central configuration. All paths/keys are read from environment variables
so the same code runs unmodified locally, in Colab (via os.environ set from
a Colab secrets/form cell), or in production."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


@dataclass
class Settings:
    # Storage
    data_dir: str = field(default_factory=lambda: _env("FACTORY_DATA_DIR", "./data"))
    db_path: str = field(default_factory=lambda: _env("FACTORY_DB_PATH", "./data/factory.sqlite3"))

    # Providers (all optional at import time — only required when that
    # provider's adapter is actually invoked, so the skeleton runs with none set)
    elevenlabs_api_key: str = field(default_factory=lambda: _env("ELEVENLABS_API_KEY"))
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    replicate_api_key: str = field(default_factory=lambda: _env("REPLICATE_API_KEY"))

    # Job execution
    job_poll_interval_s: float = 1.0
    job_max_retries: int = 3

    def ensure_dirs(self) -> None:
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        for sub in ("assets", "renders", "exports", "cache"):
            os.makedirs(os.path.join(self.data_dir, sub), exist_ok=True)


settings = Settings()
