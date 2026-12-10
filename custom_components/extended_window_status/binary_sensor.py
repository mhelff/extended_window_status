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

from .const import DOMAIN, STATE_OPEN, STATE_TILTED, WING_NAMES
from .helpers import (
    compute_window_state,
    compute_wing_states,
    window_icon,
    wing_entity_ids,
)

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
    wings: list[dict] = data["wings"]
    window_type: str = data.get("window_type", "tilt")
    uid_base: str = data.get("_uid_base") or entry.entry_id

    num_wings = len(wings)
    wing_names = WING_NAMES.get(num_wings, [str(i + 1) for i in range(num_wings)])

    async_add_entities(
        [
            ExtendedWindowBinarySensor(
                name=name,
                uid_base=uid_base,
                wings=wings,
                wing_names=wing_names,
                window_type=window_type,
            )
        ]
    )
    _LOGGER.debug("Added extended window binary sensor for %s (%d wings)", name, num_wings)


class ExtendedWindowBinarySensor(BinarySensorEntity, RestoreEntity):
    """Binary sensor that is ON whenever the window is open or tilted.

    Extra attributes: window_status, window_type, num_wings, wing_{name} per wing.
    """

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "extended_window_binary"
    _attr_device_class = BinarySensorDeviceClass.WINDOW
    _attr_should_poll = False

    def __init__(
        self,
        name: str,
        uid_base: str,
        wings: list[dict],
        wing_names: list[str],
        window_type: str,
    ) -> None:
        """Initialize the binary sensor."""
        self._wings = wings
        self._wing_names = wing_names
        self._window_type = window_type
        self._window_status: str | None = None
        self._wing_states: dict[str, str | None] = {}
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{uid_base}_binary"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid_base)},
            name=name,
            manufacturer="Extended window status",
            model="Virtual window sensor",
        )
        self._attr_is_on: bool | None = None
        self._attr_icon = window_icon(None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose window status, type, wing list, wing count and per-wing states."""
        return {
            ATTR_WINDOW_STATUS: self._window_status,
            "window_type": self._window_type,
            "num_wings": len(self._wings),
            "wings": ",".join(self._wing_names),
            **self._wing_states,
        }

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
            status = compute_window_state(self.hass, self._wings, _LOGGER, caller)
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
            self._wing_states = {}
            self._window_status = None
            self._attr_is_on = None
            self._attr_icon = window_icon(None)
