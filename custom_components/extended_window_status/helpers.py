"""Shared state-computation helpers for Extended window status."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .const import MODE_ROTARY_TILT, STATE_CLOSED, STATE_OPEN, STATE_TILTED

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_ICON_MAP: dict[str, str] = {
    STATE_OPEN: "mdi:window-open",
    STATE_TILTED: "mdi:window-open-variant",
}
_ICON_DEFAULT = "mdi:window-closed"


def compute_window_state(
    hass: "HomeAssistant",
    base_entity: str,
    second_entity: str,
    mode: str,
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Derive closed/open/tilted from two source entity states.

    Returns one of STATE_CLOSED, STATE_OPEN, STATE_TILTED, or None when the
    state cannot be determined (unavailable / invalid source values).
    """
    base_state = hass.states.get(base_entity)
    second_state = hass.states.get(second_entity)

    if base_state is None or second_state is None:
        logger.warning(
            "Missing state for %s or %s — %s set unavailable",
            base_entity,
            second_entity,
            caller_id,
        )
        return None

    if mode == MODE_ROTARY_TILT:
        base_on = base_state.state == "on"
        try:
            rotation = float(second_state.state)
        except (ValueError, TypeError):
            logger.error(
                "Invalid rotation value '%s' for %s",
                second_state.state,
                second_entity,
            )
            return None

        if not base_on:
            return STATE_CLOSED
        if rotation == 0:
            return STATE_OPEN
        if rotation > 0:
            return STATE_TILTED
        return None

    else:  # MODE_BINARY_TILT
        first_on = base_state.state == "on"
        second_on = second_state.state == "on"

        if not first_on and not second_on:
            return STATE_CLOSED
        if first_on and second_on:
            return STATE_OPEN
        if not first_on and second_on:
            return STATE_TILTED
        # first_on=True, second_on=False — physically impossible for this sensor layout
        logger.warning(
            "Invalid state combination for %s: first_on=%s, second_on=%s",
            caller_id,
            first_on,
            second_on,
        )
        return None


def window_icon(state: str | None) -> str:
    """Return the mdi icon for the given window-state key."""
    return _ICON_MAP.get(state or "", _ICON_DEFAULT)
