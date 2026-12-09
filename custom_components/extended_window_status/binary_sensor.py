import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, MODE_ROTARY_TILT, STATE_OPEN, STATE_TILTED
from .helpers import compute_window_state, window_icon

_LOGGER = logging.getLogger(__name__)

ATTR_WINDOW_STATUS = "window_status"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up extended window binary sensor from a config entry."""
    _LOGGER.debug(
        "Setting up extended window binary sensor for config entry: %s", entry.entry_id
    )

    data: dict[str, Any] = {**entry.data, **entry.options}
    name = data[CONF_NAME]
    base_entity = data["base_entity"]
    second_entity = data["second_entity"]
    mode = data.get("mode", MODE_ROTARY_TILT)

    unique_id_base = f"{base_entity}_{second_entity}_{mode}"

    async_add_entities(
        [
            ExtendedWindowBinarySensor(
                name=name,
                unique_id_base=unique_id_base,
                base_entity=base_entity,
                second_entity=second_entity,
                mode=mode,
            )
        ]
    )
    _LOGGER.debug("Added extended window binary sensor for %s", name)


class ExtendedWindowBinarySensor(BinarySensorEntity, RestoreEntity):
    """Binary sensor that is ON whenever the window is open or tilted.

    The detailed state (closed / tilted / open) is exposed as the
    ``window_status`` extra state attribute.
    """

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "extended_window_binary"
    _attr_device_class = BinarySensorDeviceClass.WINDOW
    _attr_should_poll = False

    def __init__(
        self,
        name: str,
        unique_id_base: str,
        base_entity: str,
        second_entity: str,
        mode: str,
    ) -> None:
        """Initialize the binary sensor."""
        self._base_entity = base_entity
        self._second_entity = second_entity
        self._mode = mode
        self._window_status: str | None = None
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{unique_id_base}_binary"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, unique_id_base)},
            name=name,
            manufacturer="Extended window status",
            model="Virtual window sensor",
        )
        self._attr_is_on: bool | None = None
        self._attr_icon = window_icon(None)

        _LOGGER.debug(
            "Initialized binary sensor %s (mode=%s, base=%s, second=%s)",
            self._attr_unique_id,
            mode,
            base_entity,
            second_entity,
        )

    async def async_added_to_hass(self) -> None:
        """Restore previous state and subscribe to source-entity changes."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last:
            self._attr_is_on = last.state == "on"
            self._window_status = last.attributes.get(ATTR_WINDOW_STATUS)
            self._attr_icon = window_icon(self._window_status)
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
        """Recompute is_on and window_status."""
        try:
            status = compute_window_state(
                self.hass,
                self._base_entity,
                self._second_entity,
                self._mode,
                _LOGGER,
                self.entity_id or self._attr_unique_id,
            )
            self._window_status = status
            self._attr_is_on = (
                status in (STATE_OPEN, STATE_TILTED) if status is not None else None
            )
            self._attr_icon = window_icon(status)
            _LOGGER.debug(
                "Updated binary sensor %s: is_on=%s window_status=%s",
                self.entity_id,
                self._attr_is_on,
                status,
            )
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._window_status = None
            self._attr_is_on = None
            self._attr_icon = window_icon(None)

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Expose the detailed window status as an attribute."""
        return {ATTR_WINDOW_STATUS: self._window_status}
