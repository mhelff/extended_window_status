import logging
import re
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo, async_get as async_get_device_registry
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.const import CONF_DEVICE_ID

from .const import DOMAIN, MODE_ROTARY_TILT, MODE_BINARY_TILT

_LOGGER = logging.getLogger(__name__)

STATE_CLOSED = "closed"
STATE_OPEN = "open"
STATE_TILTED = "tilted"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up extended window sensor from a config entry."""
    _LOGGER.debug("Setting up extended window sensor for config entry: %s", entry.entry_id)

    # Merge options over data so options-flow changes are picked up after reload
    data: dict[str, Any] = {**entry.data, **entry.options}

    device_id = data[CONF_DEVICE_ID]
    base_entity = data["base_entity"]
    second_entity = data["second_entity"]
    device_name = data["device_name"]
    mode = data.get("mode", MODE_ROTARY_TILT)

    device_registry = async_get_device_registry(hass)
    device_entry = device_registry.async_get(device_id)
    if not device_entry:
        _LOGGER.error("Device with ID %s not found in device registry", device_id)
        return

    async_add_entities(
        [
            ExtendedWindowStatus(
                device_identifiers=device_entry.identifiers,
                base_entity=base_entity,
                second_entity=second_entity,
                device_name=device_name,
                mode=mode,
            )
        ]
    )
    _LOGGER.debug("Added extended window sensor for device %s", device_name)


class ExtendedWindowStatus(SensorEntity, RestoreEntity):
    """Sensor that derives open/closed/tilted from two source entities."""

    _attr_has_entity_name = True
    _attr_translation_key = DOMAIN
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATE_CLOSED, STATE_OPEN, STATE_TILTED]
    _attr_should_poll = False

    def __init__(
        self,
        device_identifiers: set,
        base_entity: str,
        second_entity: str,
        device_name: str,
        mode: str,
    ) -> None:
        """Initialize the sensor."""
        self._base_entity = base_entity
        self._second_entity = second_entity
        self._mode = mode
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{base_entity}_{second_entity}_{mode}"
        self._attr_device_info = DeviceInfo(identifiers=device_identifiers)
        self._attr_native_value: str | None = None
        self._update_icon(None)

        _LOGGER.debug(
            "Initialized sensor %s (mode=%s, base=%s, second=%s)",
            self._attr_unique_id,
            mode,
            base_entity,
            second_entity,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def async_added_to_hass(self) -> None:
        """Restore previous state and subscribe to source-entity changes."""
        await super().async_added_to_hass()

        # Restore last known state so it is not None after restart
        last = await self.async_get_last_state()
        if last and last.state in (self._attr_options or []):
            self._attr_native_value = last.state
            self._update_icon(last.state)

        self._remove_listeners.append(
            async_track_state_change_event(
                self.hass,
                [self._base_entity, self._second_entity],
                self._async_state_changed,
            )
        )
        # Compute from current states right away (may differ from restored state)
        await self._async_update_state()
        _LOGGER.debug("Set up state change listeners for %s", self.entity_id)

    async def async_will_remove_from_hass(self) -> None:
        """Clean up listeners."""
        for remove in self._remove_listeners:
            remove()
        self._remove_listeners.clear()
        await super().async_will_remove_from_hass()
        _LOGGER.debug("Removed state change listeners for %s", self.entity_id)

    # ------------------------------------------------------------------
    # State update
    # ------------------------------------------------------------------

    async def _async_state_changed(self, event: Event) -> None:
        """Handle state change of a source entity."""
        await self._async_update_state()
        self.async_write_ha_state()

    async def _async_update_state(self) -> None:
        """Compute and store the new native_value from source entity states."""
        base_state = self.hass.states.get(self._base_entity)
        second_state = self.hass.states.get(self._second_entity)

        if base_state is None or second_state is None:
            _LOGGER.warning(
                "Missing state for %s or %s — setting unavailable",
                self._base_entity,
                self._second_entity,
            )
            self._attr_native_value = None
            self._update_icon(None)
            return

        try:
            new_value: str | None

            if self._mode == MODE_ROTARY_TILT:
                base_on = base_state.state == "on"
                try:
                    rotation = float(second_state.state)
                except (ValueError, TypeError):
                    _LOGGER.error(
                        "Invalid rotation value '%s' for %s",
                        second_state.state,
                        self._second_entity,
                    )
                    self._attr_native_value = None
                    self._update_icon(None)
                    return

                if not base_on:
                    new_value = STATE_CLOSED
                elif rotation == 0:
                    new_value = STATE_OPEN
                elif rotation > 0:
                    new_value = STATE_TILTED
                else:
                    new_value = None

            else:  # MODE_BINARY_TILT
                first_on = base_state.state == "on"
                second_on = second_state.state == "on"

                if not first_on and not second_on:
                    new_value = STATE_CLOSED
                elif first_on and second_on:
                    new_value = STATE_OPEN
                elif not first_on and second_on:
                    new_value = STATE_TILTED
                else:
                    _LOGGER.warning(
                        "Invalid state combination for %s: first_on=%s, second_on=%s",
                        self.entity_id,
                        first_on,
                        second_on,
                    )
                    new_value = None

            self._attr_native_value = new_value
            self._update_icon(new_value)
            _LOGGER.debug("Updated state for %s: %s", self.entity_id, new_value)

        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_native_value = None
            self._update_icon(None)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _update_icon(self, state: str | None) -> None:
        """Set icon based on current state."""
        self._attr_icon = {
            STATE_OPEN: "mdi:window-open",
            STATE_TILTED: "mdi:window-open-variant",
        }.get(state or "", "mdi:window-closed")
