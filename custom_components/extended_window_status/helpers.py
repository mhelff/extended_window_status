"""Shared state-computation helpers for Extended window status."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .const import (
    SENSOR_TYPE_DOUBLE,
    SENSOR_TYPE_ROTARY,
    SENSOR_TYPE_SIMPLE,
    STATE_CLOSED,
    STATE_OPEN,
    STATE_TILTED,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_ICON_MAP: dict[str, str] = {
    STATE_OPEN: "mdi:window-open",
    STATE_TILTED: "mdi:window-open-variant",
}
_ICON_DEFAULT = "mdi:window-closed"

# Human-readable labels for mixed-state display (wing names are German, so labels match)
_STATE_LABEL: dict[str, str] = {
    STATE_CLOSED: "geschlossen",
    STATE_OPEN: "geöffnet",
    STATE_TILTED: "gekippt",
}


def compute_wing_state(
    hass: HomeAssistant,
    wing: dict,
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Compute closed/open/tilted for a single wing."""
    sensor_type = wing["sensor_type"]
    primary = wing["primary_entity"]
    secondary = wing.get("secondary_entity")

    primary_state = hass.states.get(primary)
    if primary_state is None:
        logger.warning("Missing state for %s — %s unavailable", primary, caller_id)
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
        base_on = primary_state.state == "on"
        try:
            rotation = float(sec_state.state)
        except (ValueError, TypeError):
            logger.error("Invalid rotation value '%s' for %s", sec_state.state, secondary)
            return None
        if not base_on:
            return STATE_CLOSED
        return STATE_TILTED if rotation > 0 else STATE_OPEN

    if sensor_type == SENSOR_TYPE_DOUBLE:
        if not secondary:
            logger.error("No secondary entity for double-binary wing in %s", caller_id)
            return None
        sec_state = hass.states.get(secondary)
        if sec_state is None:
            logger.warning("Missing state for %s — %s unavailable", secondary, caller_id)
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


def compute_window_state(
    hass: HomeAssistant,
    wings: list[dict],
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Aggregate states across all wings: open > tilted > closed.

    Used by the binary sensor and for icon selection.
    """
    states = [compute_wing_state(hass, w, logger, caller_id) for w in wings]
    if any(s == STATE_OPEN for s in states):
        return STATE_OPEN
    if any(s == STATE_TILTED for s in states):
        return STATE_TILTED
    if all(s is None for s in states):
        return None
    if all(s in (STATE_CLOSED, None) for s in states):
        return STATE_CLOSED
    return None


def compute_window_status_text(
    hass: HomeAssistant,
    wings: list[dict],
    wing_names: list[str],
    logger: logging.Logger,
    caller_id: str,
) -> str | None:
    """Compute the sensor display value.

    * All wings share the same state → return the machine-readable key
      ("closed" / "open" / "tilted"); HA translates it via translation_key.
    * Wings differ → return a human-readable summary like
      "links: geöffnet · rechts: geschlossen".
    * All unavailable → return None.
    """
    states = [compute_wing_state(hass, w, logger, caller_id) for w in wings]

    if all(s is None for s in states):
        return None

    non_none = [s for s in states if s is not None]
    unique = set(non_none)

    if len(unique) == 1:
        # Uniform: return the single machine-readable key (translated by HA)
        return unique.pop()

    # Mixed: build per-wing text — only mention wings that are not closed
    parts: list[str] = []
    for name, state in zip(wing_names, states):
        if state is None or state == STATE_CLOSED:
            continue
        label = _STATE_LABEL.get(state, state)
        parts.append(f"{name}: {label}" if name else label)
    return " · ".join(parts) if parts else None


def compute_wing_states(
    hass: HomeAssistant,
    wings: list[dict],
    wing_names: list[str],
    logger: logging.Logger,
    caller_id: str,
) -> dict[str, str | None]:
    """Return per-wing state keyed by attribute name (wing_{name} or wing_1)."""
    result: dict[str, str | None] = {}
    for i, (wing, name) in enumerate(zip(wings, wing_names)):
        attr_key = f"wing_{name}" if name else f"wing_{i + 1}"
        result[attr_key] = compute_wing_state(hass, wing, logger, caller_id)
    return result


def wing_entity_ids(wings: list[dict]) -> list[str]:
    """Return all tracked entity IDs across all wings."""
    ids: list[str] = []
    for wing in wings:
        ids.append(wing["primary_entity"])
        if sec := wing.get("secondary_entity"):
            ids.append(sec)
    return ids


def window_icon(state: str | None) -> str:
    """Return the mdi icon for the given window-state key."""
    return _ICON_MAP.get(state or "", _ICON_DEFAULT)
