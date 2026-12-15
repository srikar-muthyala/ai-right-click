"""Configuration loader for AI Right Click."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"

VISION_MODEL_HINTS = ("vl", "vision", "llava", "minicpm", "moondream", "gemma3", "pixtral")


def load_dotenv(env_path: Path = DEFAULT_ENV_PATH) -> None:
    """Load KEY=VALUE pairs from .env without overriding existing environment variables."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def model_supports_vision(model_name: str) -> bool:
    """Return True if an Ollama model name likely accepts image inputs."""
    lower = model_name.lower()
    return any(hint in lower for hint in VISION_MODEL_HINTS)


@dataclass
class AppConfig:
    """Runtime settings for trigger timing, AI backends, and capture."""

    backend: str = "auto"  # auto | gemini | openai | ollama
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_base_url: str = ""
    openai_model: str = "gpt-4o-mini"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:7b"
    hold_ms: int = 420
    move_tolerance_px: int = 12
    max_image_width: int = 1280
    jpeg_quality: int = 75

    @classmethod
    def load(
        cls,
        config_path: Path = DEFAULT_CONFIG_PATH,
        env_path: Path = DEFAULT_ENV_PATH,
    ) -> "AppConfig":
        """Load settings from .env, config.json, and environment variables."""
        load_dotenv(env_path)
        data: dict = {}
        if config_path.is_file():
            try:
                loaded = json.loads(config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, json.JSONDecodeError):
                data = {}

        def pick(env_key: str, json_key: str, default):
            val = os.environ.get(env_key)
            if val is not None and val != "":
                return val
            return data.get(json_key, default)

        return cls(
            backend=str(pick("AIRC_BACKEND", "backend", "auto")).lower(),
            gemini_api_key=str(pick("GEMINI_API_KEY", "gemini_api_key", "")),
            gemini_model=str(pick("AIRC_GEMINI_MODEL", "gemini_model", "gemini-3.5-flash-lite")),
            openai_api_key=str(pick("OPENAI_API_KEY", "openai_api_key", "")),
            openai_base_url=str(pick("OPENAI_BASE_URL", "openai_base_url", "")),
            openai_model=str(pick("AIRC_OPENAI_MODEL", "openai_model", "gpt-4o-mini")),
            ollama_base_url=str(pick("OLLAMA_BASE_URL", "ollama_base_url", "http://localhost:11434")).rstrip("/"),
            ollama_model=str(pick("OLLAMA_MODEL", "ollama_model", "qwen2.5-coder:7b")),
            hold_ms=int(pick("AIRC_HOLD_MS", "hold_ms", 420)),
            move_tolerance_px=int(pick("AIRC_MOVE_TOLERANCE_PX", "move_tolerance_px", 12)),
            max_image_width=int(pick("AIRC_MAX_IMAGE_WIDTH", "max_image_width", 1280)),
            jpeg_quality=int(pick("AIRC_JPEG_QUALITY", "jpeg_quality", 75)),
        )
