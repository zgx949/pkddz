"""Validated physical-seat choices and resolved immutable performance snapshots."""

import hashlib
import json
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    field_validator,
    model_validator,
)

from pkddz.agents import personas
from pkddz.show import DEFAULT_VOICE_PROFILES, SeatPresentation
from pkddz.store import JsonObject

NAME_LIMIT = 16
STYLE_LIMIT = 240
type PersonaId = Literal["pepper", "tvb", "sichuan", "neutral", "custom"]
type VoiceProfile = Literal["playful", "tvb", "sichuan"]
PRESETS: tuple[PersonaId, ...] = ("pepper", "tvb", "sichuan")
VOICES: tuple[VoiceProfile, ...] = ("playful", "tvb", "sichuan")
_LABELS = {
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "claude": "Claude",
    "gemini": "Gemini",
    "greedy_bot": "Greedy Bot",
    "random_bot": "Random Bot",
}


class RoleModel(BaseModel):
    """No coercion or unknown fields at the role boundary."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class SeatRole(RoleModel):
    """An array position identifies the physical seat, never a rotating role."""

    display_name: Annotated[StrictStr, Field(min_length=1, max_length=NAME_LIMIT)]
    persona_id: PersonaId
    custom_style: Annotated[StrictStr, Field(max_length=STYLE_LIMIT)] = ""
    voice_profile: VoiceProfile

    @field_validator("display_name", "custom_style")
    @classmethod
    def text(cls, value: str) -> str:
        """Accept only visible plain text; presentation always escapes the value."""
        if any(
            unicodedata.category(char).startswith("C") or char in "<>`"
            for char in value
        ):
            raise ValueError("Role text must be plain visible text")
        return value.strip()

    @model_validator(mode="after")
    def style(self) -> Self:
        """Custom styles are nonempty; preset requests cannot smuggle extra text."""
        if not self.display_name or (self.persona_id == "custom") != bool(
            self.custom_style
        ):
            raise ValueError("Invalid role name or custom style")
        return self


type Roles = tuple[SeatRole, SeatRole, SeatRole]


class RoleLabel(RoleModel):
    """Only public names and voice selection leave the private snapshot."""

    display_name: str
    voice_profile: VoiceProfile


class RoleOption(RoleModel):
    """One approved static option, without provider discovery."""

    id: str
    label: str


class RoleOptions(RoleModel):
    """Public capabilities are mechanically exported alongside the create model."""

    format: Literal["pkddz-role-options/v1"] = "pkddz-role-options/v1"
    presets: tuple[RoleOption, ...]
    voices: tuple[RoleOption, ...]
    defaults: Roles
    max_name_length: int = NAME_LIMIT
    max_style_length: int = STYLE_LIMIT


class ResolvedRole(SeatRole):
    """Resolved preset text and voice are stored, never re-resolved on replay."""

    resolved_persona: personas.PersonaProfile
    resolved_voice_id: str

    def performance(self) -> personas.RolePerformance:
        """Build the agent's own style value without any other seat's style."""
        index = None
        if self.persona_id in PRESETS:
            index = PRESETS.index(self.persona_id)
        return personas.RolePerformance(self.display_name, self.resolved_persona, index)


class RoleSnapshot(RoleModel):
    """Content hash is an integrity/cache identity, not authentication."""

    format: Literal["pkddz-seat-roles/v1"] = "pkddz-seat-roles/v1"
    game_id: str
    customized: StrictBool
    performance_enabled: StrictBool
    roles: tuple[ResolvedRole, ResolvedRole, ResolvedRole]
    identity: Annotated[StrictStr, Field(pattern=r"^[a-f0-9]{64}$")]

    @model_validator(mode="after")
    def integrity(self) -> Self:
        """Reject corrupt snapshots instead of silently changing historical roles."""
        if self.identity != role_digest(
            self.model_dump(mode="json", exclude={"identity"})
        ):
            raise ValueError("Role snapshot integrity mismatch")
        return self

    def names(self) -> tuple[str, ...]:
        """Public physical names, suitable for quoted JSON and spectator cues."""
        if not self.customized:
            return tuple(role.resolved_persona.name for role in self.roles)
        return tuple(role.display_name for role in self.roles)

    def labels(self) -> tuple[RoleLabel, ...]:
        """Exclude custom/resolved style text from all public service responses."""
        return tuple(
            RoleLabel(display_name=role.display_name, voice_profile=role.voice_profile)
            for role in self.roles
        )

    def revision(self) -> int:
        """Leave legacy default revisions intact; custom identities seed a safe int."""
        if not self.customized:
            return 1
        return int(self.identity[:11], 16) + 1


def role_digest(value: object) -> str:
    """Hash canonical Unicode JSON, including game and all resolved values."""
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def default_roles() -> Roles:
    """Friendly short defaults for the next-game editor."""
    names = ("团团", "阿姐", "川妹儿")
    return tuple(
        SeatRole(
            display_name=names[seat],
            persona_id=PRESETS[seat],
            voice_profile=VOICES[seat],
        )
        for seat in range(3)
    )  # type: ignore[return-value]  # fixed validated literal triples


def resolve_snapshot(
    game_id: str,
    roles: Roles | None,
    defaults: Sequence[str],
    *,
    voices: Mapping[int, str] | None = None,
    enabled: bool = True,
) -> RoleSnapshot:
    """Resolve once at admission; omitted requests preserve old names and voice IDs."""
    customized = roles is not None
    selected: tuple[SeatRole, ...] = roles or ()
    if roles is None:
        selected = tuple(
            role.model_copy(update={"display_name": defaults[seat]})
            for seat, role in enumerate(default_roles())
        )
    resolved = tuple(
        _resolve(role, seat, voices, customized=customized)
        for seat, role in enumerate(selected)
    )
    body = {
        "format": "pkddz-seat-roles/v1",
        "game_id": game_id,
        "customized": customized,
        "performance_enabled": enabled,
        "roles": [role.model_dump(mode="json") for role in resolved],
    }
    return RoleSnapshot.model_validate({**body, "identity": role_digest(body)})


def _resolve(
    role: SeatRole, seat: int, voices: Mapping[int, str] | None, *, customized: bool
) -> ResolvedRole:
    profile = personas.NEUTRAL
    if role.persona_id in PRESETS:
        profile = personas.PERSONAS[PRESETS.index(role.persona_id)]
    if role.persona_id == "custom":
        profile = personas.PersonaProfile(
            "自定义角色",
            role.display_name,
            role.voice_profile,
            role.custom_style,
            "好戏开始啦",
            "根据公开局势，稳稳寻找出牌机会",
        )
    voice = (voices or {}).get(seat, "")
    if customized:
        voice = DEFAULT_VOICE_PROFILES[VOICES.index(role.voice_profile)].voice_id
    return ResolvedRole(
        **role.model_dump(), resolved_persona=profile, resolved_voice_id=voice
    )


def public_options() -> JsonObject:
    """Static capabilities only: no cloud discovery, synthesis or credential access."""
    return {
        "format": "pkddz-role-options/v1",
        "presets": [
            {"id": key, "label": profile.name}
            for key, profile in zip(
                (*PRESETS, "neutral"),
                (*personas.PERSONAS, personas.NEUTRAL),
                strict=True,
            )
        ],
        "voices": [
            {"id": key, "label": profile.voice}
            for key, profile in zip(VOICES, personas.PERSONAS, strict=True)
        ],
        "defaults": [role.model_dump(mode="json") for role in default_roles()],
        "max_name_length": NAME_LIMIT,
        "max_style_length": STYLE_LIMIT,
    }


def legacy_names(players: Sequence[str]) -> tuple[str, ...]:
    """Classic identities remain explicitly distinct from performance nicknames."""
    return tuple(_LABELS[kind] for kind in players)


def role_presentations(
    snapshot: RoleSnapshot | None,
    seats: Sequence[SeatPresentation],
    mapping: Sequence[int] = (0, 1, 2),
) -> tuple[SeatPresentation, ...]:
    """Change only display/voice; preserve every real agent identity and seat."""
    if snapshot is None:
        return tuple(seats)
    if tuple(sorted(mapping)) != (0, 1, 2):
        raise ValueError("Invalid role physical mapping")
    return tuple(
        seat.model_copy(
            update={
                "display_name": snapshot.roles[mapping[int(seat.seat)]].display_name,
                "voice": snapshot.roles[mapping[int(seat.seat)]].resolved_voice_id,
            }
        )
        for seat in seats
    )
