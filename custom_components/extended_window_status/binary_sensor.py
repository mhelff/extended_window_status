import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DOMAIN,
    STATE_CLOSED,
    STATE_OPEN,
    STATE_TILTED,
    WINDOW_TYPE_SKYLIGHT,
    WINDOW_TYPE_SLIDING,
    WING_NAMES,
)
from .helpers import (
    compute_enum_state,
    compute_window_state,
    enum_icon,
    window_icon,
    wing_entity_ids,
)

_LOGGER = logging.getLogger(__name__)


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
    """Binary sensor: ON when at least one wing is open or tilted.

    The icon mirrors the extended status sensor — it reflects the exact
    combination of wing states rather than a generic open/closed icon.
    """

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "extended_window_binary"
    _attr_should_poll = False

    def __init__(
        self,
        name: str,
        uid_base: str,
        wings: list[dict],
        wing_names: list[str],
        window_type: str,
    ) -> None:
        self._wings = wings
        self._wing_names = wing_names
        self._window_type = window_type
        self._remove_listeners: list = []

        self._attr_device_class = (
            BinarySensorDeviceClass.DOOR
            if window_type == WINDOW_TYPE_SLIDING
            else BinarySensorDeviceClass.WINDOW
        )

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
        """Expose window type, wing count and wing list."""
        return {
            "window_type": self._window_type,
            "num_wings": len(self._wings),
            "wings": ",".join(self._wing_names),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last:
            self._attr_is_on = last.state == "on"
            last_icon = last.attributes.get("icon")
            if last_icon and last_icon.startswith("extwindow:"):
                self._attr_icon = last_icon
            elif self._window_type == WINDOW_TYPE_SKYLIGHT:
                self._attr_icon = enum_icon(
                    STATE_OPEN if self._attr_is_on else STATE_CLOSED, WINDOW_TYPE_SKYLIGHT
                )
            else:
                self._attr_icon = window_icon(STATE_OPEN if last.state == "on" else STATE_CLOSED)

        # Skylights: track only the primary contact sensor — rotation sensor is irrelevant here.
        tracked = (
            [self._wings[0]["primary_entity"]]
            if self._window_type == WINDOW_TYPE_SKYLIGHT
            else wing_entity_ids(self._wings)
        )
        self._remove_listeners.append(
            async_track_state_change_event(self.hass, tracked, self._async_state_changed)
        )
        initial_ready = (
            self.hass.states.get(self._wings[0]["primary_entity"]) is not None
            if self._window_type == WINDOW_TYPE_SKYLIGHT
            else all(self.hass.states.get(e) is not None for e in wing_entity_ids(self._wings))
        )
        if initial_ready:
            await self._async_update_state()
        _LOGGER.debug("Set up state change listeners for %s", self.entity_id)

    async def async_will_remove_from_hass(self) -> None:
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

            # Skylight: mirror the primary contact sensor directly.
            # The rotation sensor has no effect on the binary on/off value.
            if self._window_type == WINDOW_TYPE_SKYLIGHT:
                primary = self.hass.states.get(self._wings[0]["primary_entity"])
                if primary is None or primary.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                    self._attr_available = False
                    self._attr_is_on = None
                    self._attr_icon = enum_icon(STATE_CLOSED, WINDOW_TYPE_SKYLIGHT)
                else:
                    self._attr_available = True
                    self._attr_is_on = primary.state == "on"
                    self._attr_icon = enum_icon(
                        STATE_OPEN if self._attr_is_on else STATE_CLOSED, WINDOW_TYPE_SKYLIGHT
                    )
                _LOGGER.debug(
                    "Updated skylight binary sensor %s: is_on=%s",
                    self.entity_id, self._attr_is_on,
                )
                return

            status = compute_window_state(self.hass, self._wings, _LOGGER, caller)
            if status is None:
                self._attr_available = False
                self._attr_is_on = None
                self._attr_icon = window_icon(None)
            else:
                self._attr_available = True
                self._attr_is_on = status in (STATE_OPEN, STATE_TILTED)
                enum_state = compute_enum_state(
                    self.hass, self._wings, self._wing_names, _LOGGER, caller
                )
                self._attr_icon = enum_icon(enum_state, self._window_type)
            _LOGGER.debug(
                "Updated binary sensor %s: is_on=%s available=%s",
                self.entity_id, self._attr_is_on, self._attr_available,
            )
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_available = False
            self._attr_is_on = None
            self._attr_icon = window_icon(None)
