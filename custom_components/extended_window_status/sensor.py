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

from .const import DOMAIN, MODE_ROTARY_TILT, STATE_CLOSED, STATE_OPEN, STATE_TILTED
from .helpers import compute_window_state, window_icon

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up extended window sensor from a config entry."""
    _LOGGER.debug("Setting up extended window sensor for config entry: %s", entry.entry_id)

    data: dict[str, Any] = {**entry.data, **entry.options}
    name = data[CONF_NAME]
    base_entity = data["base_entity"]
    second_entity = data["second_entity"]
    mode = data.get("mode", MODE_ROTARY_TILT)

    unique_id_base = f"{base_entity}_{second_entity}_{mode}"

    async_add_entities(
        [
            ExtendedWindowStatus(
                name=name,
                unique_id_base=unique_id_base,
                base_entity=base_entity,
                second_entity=second_entity,
                mode=mode,
            )
        ]
    )
    _LOGGER.debug("Added extended window sensor for %s", name)


class ExtendedWindowStatus(SensorEntity, RestoreEntity):
    """Enum sensor that shows the detailed open/closed/tilted state."""

    _attr_has_entity_name = True
    _attr_translation_key = DOMAIN
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [STATE_CLOSED, STATE_OPEN, STATE_TILTED]
    _attr_should_poll = False

    def __init__(
        self,
        name: str,
        unique_id_base: str,
        base_entity: str,
        second_entity: str,
        mode: str,
    ) -> None:
        """Initialize the sensor."""
        self._base_entity = base_entity
        self._second_entity = second_entity
        self._mode = mode
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{unique_id_base}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, unique_id_base)},
            name=name,
            manufacturer="Extended window status",
            model="Virtual window sensor",
        )
        self._attr_native_value: str | None = None
        self._attr_icon = window_icon(None)

        _LOGGER.debug(
            "Initialized sensor %s (mode=%s, base=%s, second=%s)",
            self._attr_unique_id,
            mode,
            base_entity,
            second_entity,
        )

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
                [self._base_entity, self._second_entity],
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
        """Handle state change of a source entity."""
        await self._async_update_state()
        self.async_write_ha_state()

    async def _async_update_state(self) -> None:
        """Recompute native_value via shared helper."""
        try:
            new_value = compute_window_state(
                self.hass,
                self._base_entity,
                self._second_entity,
                self._mode,
                _LOGGER,
                self.entity_id or self._attr_unique_id,
            )
            self._attr_native_value = new_value
            self._attr_icon = window_icon(new_value)
            _LOGGER.debug("Updated state for %s: %s", self.entity_id, new_value)
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_native_value = None
            self._attr_icon = window_icon(None)
