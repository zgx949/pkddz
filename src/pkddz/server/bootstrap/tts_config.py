"""Explicit Seed configuration and safe server-owned credential assembly."""

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from pkddz.server.arena.arena_config import read_credential
from pkddz.show import DEFAULT_VOICE_PROFILES
from pkddz.tts import TTSError, VolcengineSeed3Provider


class TTSConfig(BaseModel):
    """Cloud mode accepts a credential variable name, never a plaintext secret."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    mode: Literal["volcengine_seed3"]
    api_key_env: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")] = (
        "VOLCENGINE_TTS_API_KEY"
    )
    env_file: Path | None = None
    model_id: str = "doubao-seed-tts-3.0"
    base_url: str = "https://voice.cn-beijing.volces.com"
    sample_rate: Literal[24000] = 24000
    timeout_s: Annotated[float, Field(gt=0)] = 8.0
    max_concurrency: Annotated[int, Field(strict=True, ge=1, le=16)] = 3
    seat_voices: tuple[str, str, str] | None = None

    @field_validator("env_file")
    @classmethod
    def relative(cls, value: Path | None, info: ValidationInfo) -> Path | None:
        """Resolve only relative to the explicit manifest directory."""
        if value is None or value.is_absolute():
            return value
        if not isinstance(info.context, dict) or not isinstance(
            info.context.get("base"), Path
        ):
            raise ValueError("Manifest path context required")
        return info.context["base"] / value  # type: ignore[no-any-return]

    def voices(self) -> Mapping[int, str]:
        """One voice per physical seat; custom triples override only identity."""
        voices = self.seat_voices
        if voices is None:
            return dict(
                enumerate(profile.voice_id for profile in DEFAULT_VOICE_PROFILES)
            )
        return dict(enumerate(voices))

    def provider(self, directory: Path) -> VolcengineSeed3Provider:
        """Read exactly one explicit credential; construct without synthesis."""
        key = read_credential(self)
        if key is None:
            raise TTSError("Seed speech credential required")
        return VolcengineSeed3Provider(
            directory,
            key,
            base_url=self.base_url,
            model_id=self.model_id,
            sample_rate=self.sample_rate,
            timeout_s=self.timeout_s,
            max_concurrency=self.max_concurrency,
            profile_map={
                profile.voice_id: profile for profile in DEFAULT_VOICE_PROFILES
            },
        )
