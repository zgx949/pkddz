"""Isolated role fixtures; no real providers, credentials, speech or installation."""

from pkddz.server.roles.seat_roles import SeatRole


def chosen_roles():
    """Deliberately permute voices/presets independently of physical seat."""
    return (
        SeatRole(
            display_name="掌柜甲",
            persona_id="custom",
            custom_style="只属甲的武侠掌柜风格",
            voice_profile="sichuan",
        ),
        SeatRole(display_name="牌友乙", persona_id="neutral", voice_profile="playful"),
        SeatRole(display_name="港姐丙", persona_id="tvb", voice_profile="tvb"),
    )
