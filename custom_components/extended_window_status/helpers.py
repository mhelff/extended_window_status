"""Shared state-computation helpers for Extended window status."""
from __future__ import annotations

import logging
from itertools import product as _product
from typing import TYPE_CHECKING

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.translation import async_get_translations

from .const import (
    DOMAIN,
    SENSOR_TYPE_DOUBLE,
    SENSOR_TYPE_ROTARY,
    SENSOR_TYPE_SIMPLE,
    STATE_CLOSED,
    STATE_HALF_OPEN,
    STATE_OPEN,
    STATE_TILTED,
    TILT_MIN_ANGLE,
    WINDOW_TYPE_SIMPLE,
    WINDOW_TYPE_SKYLIGHT,
    WINDOW_TYPE_SLIDING,
    WINDOW_TYPE_TILT,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_ICON_MAP: dict[str, str] = {
    STATE_OPEN: "mdi:window-open",
    STATE_TILTED: "mdi:window-open-variant",
}
_ICON_DEFAULT = "mdi:window-closed"

_HA_UNAVAILABLE = {STATE_UNAVAILABLE, STATE_UNKNOWN}


def compute_wing_state(
    hass: HomeAssistant,
    wing: dict,
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Compute closed/open/tilted for a single wing.

    Returns None when any required source entity is missing, unavailable or unknown.
    """
    sensor_type = wing["sensor_type"]
    primary = wing["primary_entity"]
    secondary = wing.get("secondary_entity")

    primary_state = hass.states.get(primary)
    if primary_state is None:
        logger.warning("Missing state for %s — %s unavailable", primary, caller_id)
        return None
    if primary_state.state in _HA_UNAVAILABLE:
        return None

    if sensor_type == SENSOR_TYPE_SIMPLE:
        return STATE_OPEN if primary_state.state == "on" else STATE_CLOSED

    if sensor_type == SENSOR_TYPE_ROTARY:
        if not secondary:
            logger.error("No secondary entity for rotary wing in %s", caller_id)
            return None
        sec_state = hass.states.get(secondary)
        if sec_state is None:
            logger.warning("Missing state for %s — %s unavailable", secondary, caller_id)
            return None
        if sec_state.state in _HA_UNAVAILABLE:
            return None
        base_on = primary_state.state == "on"
        try:
            rotation = float(sec_state.state)
        except (ValueError, TypeError):
            logger.error("Invalid rotation value '%s' for %s", sec_state.state, secondary)
            return None
        if not base_on:
            return STATE_CLOSED
        # Skylight with angle config: derive state from opening percentage.
        # Returns half-open (1–50 %) or open (>50 %) instead of STATE_OPEN/TILTED.
        if wing.get("angle_open") is not None:
            pct = compute_opening_percent(hass, wing)
            if pct is None:
                return None  # rotation sensor unavailable
            if pct <= 50:
                return STATE_HALF_OPEN
            return STATE_OPEN
        # Tilt-window rotary: tilted once the angle reaches ±TILT_MIN_ANGLE, otherwise open
        return STATE_TILTED if abs(rotation) >= TILT_MIN_ANGLE else STATE_OPEN

    if sensor_type == SENSOR_TYPE_DOUBLE:
        if not secondary:
            logger.error("No secondary entity for double-binary wing in %s", caller_id)
            return None
        sec_state = hass.states.get(secondary)
        if sec_state is None:
            logger.warning("Missing state for %s — %s unavailable", secondary, caller_id)
            return None
        if sec_state.state in _HA_UNAVAILABLE:
            return None
        upper_on = primary_state.state == "on"
        lower_on = sec_state.state == "on"
        if not upper_on and not lower_on:
            return STATE_CLOSED
        if upper_on and lower_on:
            return STATE_OPEN
        if not upper_on and lower_on:
            return STATE_TILTED
        logger.warning(
            "Invalid state for %s: upper=%s lower=%s", caller_id, upper_on, lower_on
        )
        return None

    logger.error("Unknown sensor_type '%s' in %s", sensor_type, caller_id)
    return None


def compute_opening_percent(hass: HomeAssistant, wing: dict) -> int | None:
    """Return opening percentage (0–100) for a rotary wing with angle config.

    The closed position is always 0° (a stored legacy ``angle_closed`` is ignored).
    Returns None when the rotation state is unavailable or the wing has no
    opening angle configured.
    """
    angle_open = wing.get("angle_open")
    if not angle_open:
        return None
    secondary = wing.get("secondary_entity")
    if not secondary:
        return None
    sec_state = hass.states.get(secondary)
    if sec_state is None or sec_state.state in _HA_UNAVAILABLE:
        return None
    primary_state = hass.states.get(wing["primary_entity"])
    if primary_state is None or primary_state.state in _HA_UNAVAILABLE:
        return None
    if primary_state.state != "on":
        return 0  # binary sensor closed → 0%
    try:
        rotation = float(sec_state.state)
    except (ValueError, TypeError):
        return None
    pct = rotation / angle_open * 100
    return max(0, min(100, round(pct)))


def compute_window_state(
    hass: HomeAssistant,
    wings: list[dict],
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Aggregate states across all wings.

    Priority: open > unknown (None) > tilted > closed.

    If any wing is unknown and no wing is known-open, return None so callers
    can mark themselves unavailable rather than falsely reporting 'closed'.
    """
    states = [compute_wing_state(hass, w, logger, caller_id) for w in wings]
    if any(s == STATE_OPEN for s in states):
        return STATE_OPEN
    if any(s is None for s in states):
        return None   # unknown wing: can't safely say closed/tilted
    if any(s == STATE_TILTED for s in states):
        return STATE_TILTED
    return STATE_CLOSED


def compute_enum_state(
    hass: HomeAssistant,
    wings: list[dict],
    wing_names: list[str],
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Return the combined ENUM state key for the extended status sensor.

    Single wing  → plain key: ``closed`` / ``open`` / ``tilted``
    Multi-wing   → compound key: ``left-open_right-closed``
                   Returns None if any wing is unavailable.
    """
    if len(wings) == 1:
        return compute_wing_state(hass, wings[0], logger, caller_id)

    parts: list[str] = []
    for wing, name in zip(wings, wing_names, strict=True):
        state = compute_wing_state(hass, wing, logger, caller_id)
        if state is None:
            return None
        parts.append(f"{name}-{state}")
    return "_".join(parts)


def wing_enum_options(wing_names: list[str]) -> list[str]:
    """Return all valid ENUM state keys for a given set of wing names."""
    _all = [STATE_CLOSED, STATE_OPEN, STATE_TILTED]
    if len(wing_names) == 1:
        return list(_all)
    return [
        "_".join(f"{name}-{state}" for name, state in zip(wing_names, combo))
        for combo in _product(_all, repeat=len(wing_names))
    ]


def wing_entity_ids(wings: list[dict]) -> list[str]:
    """Return all tracked entity IDs across all wings."""
    ids: list[str] = []
    for wing in wings:
        ids.append(wing["primary_entity"])
        if sec := wing.get("secondary_entity"):
            ids.append(sec)
    return ids


def window_icon(state: str | None) -> str:
    """Return the mdi icon for the given aggregated window-state key (binary sensor)."""
    return _ICON_MAP.get(state or "", _ICON_DEFAULT)


# Sliding-door icons map compound ENUM keys to dedicated sliding icons.
_SLIDING_ICON_MAP: dict[str, str] = {
    "left-closed_right-closed": "sliding-closed",
    "left-open_right-closed":   "sliding-left-open",
    "left-closed_right-open":   "sliding-right-open",
    "left-open_right-open":     "sliding-open",
    STATE_CLOSED: "sliding-closed",
    STATE_OPEN:   "sliding-open",
}


def skylight_icon(opening_percent: int | None) -> str:
    """Return the extwindow icon for a skylight based on its opening percentage."""
    if opening_percent is None or opening_percent == 0:
        return "extwindow:skylight-closed"
    if opening_percent <= 50:
        return "extwindow:skylight-half"
    return "extwindow:skylight-open"


def enum_icon(enum_key: str | None, window_type: str | None = None) -> str:
    """Return the extwindow icon for an ENUM state key.

    For sliding doors a dedicated set of icons is used so the sensor icon
    looks like a sliding door instead of a hinged window.
    For skylights the skylight-closed/-half/-open icons are used.
    """
    if window_type == WINDOW_TYPE_SLIDING:
        icon = _SLIDING_ICON_MAP.get(enum_key or "", "sliding-closed")
        return f"extwindow:{icon}"
    if window_type == WINDOW_TYPE_SKYLIGHT:
        if enum_key == STATE_CLOSED:
            return "extwindow:skylight-closed"
        if enum_key == STATE_HALF_OPEN:
            return "extwindow:skylight-half"
        return "extwindow:skylight-open"
    if not enum_key:
        return "extwindow:closed"
    return f"extwindow:{enum_key}"


async def async_device_info(
    hass: HomeAssistant, uid_base: str, name: str, window_type: str
) -> DeviceInfo:
    """Device info whose model is the window type label in the HA language.

    The device model is not translatable in HA, so the label of the type selector
    (``selector.window_type.options``) is resolved once at setup. Entries of the former
    type "simple" are shown as tilt / multi-wing windows.
    """
    key = WINDOW_TYPE_TILT if window_type == WINDOW_TYPE_SIMPLE else window_type
    translations = await async_get_translations(
        hass, hass.config.language, "selector", [DOMAIN]
    )
    model = translations.get(
        f"component.{DOMAIN}.selector.window_type.options.{key}", key
    )
    return DeviceInfo(
        identifiers={(DOMAIN, uid_base)},
        name=name,
        manufacturer="Extended window status",
        model=model,
    )
