import logging
from typing import Any, ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, PERCENTAGE, EntityCategory
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DOMAIN,
    STATE_CLOSED,
    STATE_HALF_OPEN,
    STATE_OPEN,
    STATE_TILTED,
    WINDOW_TYPE_SKYLIGHT,
    WING_NAMES,
)
from .helpers import (
    compute_enum_state,
    compute_opening_percent,
    compute_wing_state,
    enum_icon,
    skylight_icon,
    window_icon,
    wing_entity_ids,
    wing_enum_options,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up extended window sensor and per-wing sensors from a config entry."""
    _LOGGER.debug("Setting up extended window sensor for config entry: %s", entry.entry_id)
    data: dict[str, Any] = {**entry.data, **entry.options}
    name = data[CONF_NAME]
    wings: list[dict] = data["wings"]
    window_type: str = data.get("window_type", "tilt")
    uid_base: str = data.get("_uid_base") or entry.entry_id

    num_wings = len(wings)
    wing_names = WING_NAMES.get(num_wings, [str(i + 1) for i in range(num_wings)])
    device_info = DeviceInfo(
        identifiers={(DOMAIN, uid_base)},
        name=name,
        manufacturer="Extended window status",
        model="Virtual window sensor",
    )

    # For skylights with angle config the state is closed/half-open/open (no tilted).
    skylight_with_angles = (
        window_type == WINDOW_TYPE_SKYLIGHT
        and len(wings) == 1
        and wings[0].get("angle_closed") is not None
    )
    enum_options = (
        [STATE_CLOSED, STATE_HALF_OPEN, STATE_OPEN]
        if skylight_with_angles
        else wing_enum_options(wing_names)
    )

    entities: list[SensorEntity] = [
        ExtendedWindowStatus(
            uid_base=uid_base,
            device_info=device_info,
            wings=wings,
            wing_names=wing_names,
            window_type=window_type,
            options=enum_options,
        )
    ]
    if num_wings > 1:
        for wing, wing_name in zip(wings, wing_names, strict=True):
            entities.append(
                WingStatusSensor(
                    uid_base=uid_base,
                    device_info=device_info,
                    wing=wing,
                    wing_name=wing_name,
                )
            )

    # Skylight opening-percentage sensor (only when angle limits are configured)
    if window_type == WINDOW_TYPE_SKYLIGHT and len(wings) == 1:
        wing = wings[0]
        if wing.get("angle_closed") is not None and wing.get("angle_open") is not None:
            entities.append(
                SkylightOpeningPercentSensor(
                    uid_base=uid_base,
                    device_info=device_info,
                    wing=wing,
                )
            )

    async_add_entities(entities)
    _LOGGER.debug("Added %d sensor(s) for %s", len(entities), name)


# ---------------------------------------------------------------------------
# Extended status sensor — ENUM with compound state keys
# ---------------------------------------------------------------------------


class ExtendedWindowStatus(SensorEntity, RestoreEntity):
    """ENUM sensor: compound state key encoding all wing positions.

    1 wing  → ``closed`` / ``open`` / ``tilted``
    2 wings → ``left-open_right-closed`` etc.  (9 combinations)
    3 wings → ``left-open_center-closed_right-tilted`` etc.  (27 combinations)
    """

    _attr_has_entity_name = True
    _attr_translation_key = DOMAIN
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_should_poll = False

    def __init__(
        self,
        uid_base: str,
        device_info: DeviceInfo,
        wings: list[dict],
        wing_names: list[str],
        window_type: str,
        options: list[str] | None = None,
    ) -> None:
        self._wings = wings
        self._wing_names = wing_names
        self._window_type = window_type
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{uid_base}"
        self._attr_device_info = device_info
        self._attr_options: list[str] = options if options is not None else wing_enum_options(wing_names)
        self._attr_native_value: str | None = None
        self._attr_icon = window_icon(None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "window_type": self._window_type,
            "num_wings": len(self._wings),
            "wings": ",".join(self._wing_names),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self._attr_options:
            self._attr_native_value = last.state
            if (
                self._window_type == WINDOW_TYPE_SKYLIGHT
                and self._wings
                and self._wings[0].get("angle_closed") is not None
            ):
                self._attr_icon = skylight_icon(None)  # real value arrives on first update
            else:
                self._attr_icon = enum_icon(last.state, self._window_type)
        self._remove_listeners.append(
            async_track_state_change_event(
                self.hass, wing_entity_ids(self._wings), self._async_state_changed
            )
        )
        # Only recalculate immediately if all source entities are already loaded.
        # Otherwise keep the restored state until listeners fire.
        if all(self.hass.states.get(e) is not None for e in wing_entity_ids(self._wings)):
            await self._async_update_state()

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
            enum_state = compute_enum_state(
                self.hass, self._wings, self._wing_names, _LOGGER, caller
            )
            if enum_state is None:
                self._attr_available = False
                self._attr_native_value = None
                self._attr_icon = window_icon(None)
            else:
                self._attr_available = True
                self._attr_native_value = enum_state
                # For skylights with angle configuration, derive the icon from
                # the actual opening percentage so skylight-half is reachable.
                if (
                    self._window_type == WINDOW_TYPE_SKYLIGHT
                    and self._wings
                    and self._wings[0].get("angle_closed") is not None
                ):
                    pct = compute_opening_percent(self.hass, self._wings[0])
                    self._attr_icon = skylight_icon(pct)
                else:
                    self._attr_icon = enum_icon(enum_state, self._window_type)
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_available = False
            self._attr_native_value = None
            self._attr_icon = window_icon(None)


# ---------------------------------------------------------------------------
# Per-wing sensor
# ---------------------------------------------------------------------------


class WingStatusSensor(SensorEntity, RestoreEntity):
    """Sensor showing the state (closed / open / tilted) of a single wing.

    Marked as DIAGNOSTIC so it appears under the Diagnostics section of the
    device page rather than on the default dashboard.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "wing_state"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [STATE_CLOSED, STATE_OPEN, STATE_TILTED]
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(
        self,
        uid_base: str,
        device_info: DeviceInfo,
        wing: dict,
        wing_name: str,
    ) -> None:
        self._wing = wing
        self._remove_listeners: list = []
        self._opening_percent: int | None = None

        self._attr_unique_id = f"{DOMAIN}_{uid_base}_wing_{wing_name}"
        self._attr_name = wing_name
        self._attr_device_info = device_info
        self._attr_native_value: str | None = None
        self._attr_icon = window_icon(None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._opening_percent is not None:
            return {"opening_percent": self._opening_percent}
        return {}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in (STATE_CLOSED, STATE_OPEN, STATE_TILTED):
            self._attr_native_value = last.state
            self._attr_icon = enum_icon(last.state)
        self._remove_listeners.append(
            async_track_state_change_event(
                self.hass,
                wing_entity_ids([self._wing]),
                self._async_state_changed,
            )
        )
        if all(self.hass.states.get(e) is not None for e in wing_entity_ids([self._wing])):
            await self._async_update_state()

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
            state = compute_wing_state(
                self.hass, self._wing, _LOGGER, self.entity_id or self._attr_unique_id
            )
            if state is None:
                self._attr_available = False
                self._attr_native_value = None
                self._attr_icon = enum_icon(None)
                self._opening_percent = None
            else:
                self._attr_available = True
                self._attr_native_value = state
                self._opening_percent = compute_opening_percent(self.hass, self._wing)
                # Use skylight-specific icons when angle config is present,
                # otherwise fall back to the standard enum icon.
                if self._opening_percent is not None or self._wing.get("angle_closed") is not None:
                    self._attr_icon = skylight_icon(self._opening_percent)
                else:
                    self._attr_icon = enum_icon(state)
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_available = False
            self._attr_native_value = None
            self._attr_icon = enum_icon(None)
            self._opening_percent = None


# ---------------------------------------------------------------------------
# Skylight opening-percentage sensor
# ---------------------------------------------------------------------------


class SkylightOpeningPercentSensor(SensorEntity, RestoreEntity):
    """Numeric sensor (0–100 %) showing how far a skylight is open.

    Only created for skylight config entries that have angle_closed and
    angle_open configured.  The value is derived from the rotation sensor
    interpolated between the two configured angle limits.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "skylight_opening_percent"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_should_poll = False

    def __init__(
        self,
        uid_base: str,
        device_info: DeviceInfo,
        wing: dict,
    ) -> None:
        self._wing = wing
        self._remove_listeners: list = []

        self._attr_unique_id = f"{DOMAIN}_{uid_base}_opening_percent"
        self._attr_device_info = device_info
        self._attr_native_value: int | None = None
        self._attr_icon = skylight_icon(None)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in ("unavailable", "unknown"):
            try:
                pct = int(float(last.state))
                if 0 <= pct <= 100:
                    self._attr_native_value = pct
                    self._attr_icon = skylight_icon(pct)
            except (ValueError, TypeError):
                pass
        self._remove_listeners.append(
            async_track_state_change_event(
                self.hass,
                wing_entity_ids([self._wing]),
                self._async_state_changed,
            )
        )
        if all(self.hass.states.get(e) is not None for e in wing_entity_ids([self._wing])):
            await self._async_update_state()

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
            pct = compute_opening_percent(self.hass, self._wing)
            if pct is None:
                self._attr_available = False
                self._attr_native_value = None
                self._attr_icon = skylight_icon(None)
            else:
                self._attr_available = True
                self._attr_native_value = pct
                self._attr_icon = skylight_icon(pct)
        except Exception:
            _LOGGER.exception("Unexpected error updating %s", self.entity_id)
            self._attr_available = False
            self._attr_native_value = None
            self._attr_icon = skylight_icon(None)
