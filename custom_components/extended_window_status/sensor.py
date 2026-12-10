import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, WING_NAMES
from .helpers import (
    compute_window_state,
    compute_window_status_text,
    compute_wing_states,
    window_icon,
    wing_entity_ids,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up extended window sensor from a config entry."""
    _LOGGER.debug("Setting up extended window sensor for config entry: %s", entry.entry_id)
    data: dict[str, Any] = {**entry.data, **entry.options}
    name = data[CONF_NAME]
    wings: list[dict] = data["wings"]
    window_type: str = data.get("window_type", "tilt")
    uid_base: str = data.get("_uid_base") or entry.entry_id

    num_wings = len(wings)
    wing_names = WING_NAMES.get(num_wings, [str(i + 1) for i in range(num_wings)])

    async_add_entities(
        [
            ExtendedWindowStatus(
                name=name,
                uid_base=uid_base,
                wings=wings,
                wing_names=wing_names,
                window_type=window_type,
            )
        ]
    )
    _LOGGER.debug("Added extended window sensor for %s (%d wings)", name, num_wings)


class ExtendedWindowStatus(SensorEntity, RestoreEntity):
    """Sensor showing per-wing detail when wings differ, single state when uniform."""

    _attr_has_entity_name = True
    _attr_translation_key = DOMAIN
    _attr_should_poll = False

    def __init__(
        self,
        name: str,
        uid_base: str,
        wings: list[dict],
        wing_names: list[str],
        window_type: str,
    ) -> None:
        """Initialize the sensor."""
        self._wings = wings
        self._wing_names = wing_names
        self._window_type = window_type
        self._wing_states: dict[str, str | None] = {}
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{uid_base}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid_base)},
            name=name,
            manufacturer="Extended window status",
            model="Virtual window sensor",
        )
        self._attr_native_value: str | None = None
        self._attr_icon = window_icon(None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose window type, wing count, wing list and per-wing states."""
        return {
            "window_type": self._window_type,
            "num_wings": len(self._wings),
            "wings": ",".join(self._wing_names),
            **self._wing_states,
        }

    async def async_added_to_hass(self) -> None:
        """Restore previous state and subscribe to source-entity changes."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in ("unknown", "unavailable"):
            self._attr_native_value = last.state
            self._attr_icon = window_icon(last.state)
        self._remove_listeners.append(
            async_track_state_change_event(
                self.hass,
                wing_entity_ids(self._wings),
                self._async_state_changed,
            )
        )
        await self._async_update_state()
        _LOGGER.debug("Set up state change listeners for %s", self.entity_id)

    async def async_will_remove_from_hass(self) -> None:
        """Clean up listeners."""
        for remove in self._remove_listeners:
            remove()
        self._remove_listeners.clear()
        await super().async_will_remove_from_hass()

    async def _async_state_changed(self, event: Event) -> None:
        await self._async_update_state()
        self.async_write_ha_state()

    async def _async_update_state(self) -> None:
        try:
            caller = self.entity_id or self._attr_unique_id
            self._wing_states = compute_wing_states(
                self.hass, self._wings, self._wing_names, _LOGGER, caller
            )
            new_value = compute_window_status_text(
                self.hass, self._wings, self._wing_names, _LOGGER, caller
            )
            aggregated = compute_window_state(self.hass, self._wings, _LOGGER, caller)
            self._attr_native_value = new_value
            self._attr_icon = window_icon(aggregated)
            _LOGGER.debug("Updated state for %s: %s", self.entity_id, new_value)
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._wing_states = {}
            self._attr_native_value = None
            self._attr_icon = window_icon(None)
