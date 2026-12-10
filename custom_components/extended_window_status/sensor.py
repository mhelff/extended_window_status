import logging
from typing import Any, ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, STATE_CLOSED, STATE_OPEN, STATE_TILTED
from .helpers import compute_window_state, window_icon, wing_entity_ids

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up extended window sensor from a config entry."""
    _LOGGER.debug("Setting up extended window sensor for config entry: %s", entry.entry_id)
    data: dict[str, Any] = {**entry.data, **entry.options}
    name = data[CONF_NAME]
    wings: list[dict] = data["wings"]
    uid_base: str = data.get("_uid_base") or entry.entry_id

    async_add_entities(
        [ExtendedWindowStatus(name=name, uid_base=uid_base, wings=wings)]
    )
    _LOGGER.debug("Added extended window sensor for %s (%d wings)", name, len(wings))


class ExtendedWindowStatus(SensorEntity, RestoreEntity):
    """Enum sensor that shows the aggregated open/closed/tilted state."""

    _attr_has_entity_name = True
    _attr_translation_key = DOMAIN
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [STATE_CLOSED, STATE_OPEN, STATE_TILTED]
    _attr_should_poll = False

    def __init__(self, name: str, uid_base: str, wings: list[dict]) -> None:
        """Initialize the sensor."""
        self._wings = wings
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

    async def async_added_to_hass(self) -> None:
        """Restore previous state and subscribe to source-entity changes."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in (self._attr_options or []):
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
            new_value = compute_window_state(
                self.hass, self._wings, _LOGGER, self.entity_id or self._attr_unique_id
            )
            self._attr_native_value = new_value
            self._attr_icon = window_icon(new_value)
            _LOGGER.debug("Updated state for %s: %s", self.entity_id, new_value)
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_native_value = None
            self._attr_icon = window_icon(None)
