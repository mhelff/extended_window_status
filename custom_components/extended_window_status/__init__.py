import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import async_get as async_get_device_registry

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Migrate config entries to the current version."""

    if config_entry.version == 1:
        _LOGGER.info(
            "Migrating config entry %s from version 1 to 2", config_entry.entry_id
        )
        new_data = dict(config_entry.data)
        dr = async_get_device_registry(hass)

        device_id = new_data.pop("device_id", None)
        if device_id:
            device = dr.async_get(device_id)
            if device:
                new_data[CONF_NAME] = device.name_by_user or device.name or "Window"
                # Detach this config entry from the physical device so it no
                # longer appears as an empty card on the integration page.
                dr.async_update_device(
                    device_id, remove_config_entry_id=config_entry.entry_id
                )

        if CONF_NAME not in new_data:
            new_data[CONF_NAME] = new_data.get("device_name", "Window")
        new_data.pop("device_name", None)

        hass.config_entries.async_update_entry(
            config_entry, data=new_data, version=3
        )
        _LOGGER.info(
            "Migration of %s to v3 complete, name=%s",
            config_entry.entry_id,
            new_data[CONF_NAME],
        )
        return True

    if config_entry.version == 2:
        _LOGGER.info(
            "Migrating config entry %s from version 2 to 3", config_entry.entry_id
        )
        # V2 entries already have the correct data layout but the physical
        # Shelly/BTHome device may still list this config entry in its
        # config_entries because V1 attached to it via DeviceInfo(identifiers=
        # shelly_device.identifiers).  Reconstruct the old device_id from the
        # base_entity and clean up the stale association.
        dr = async_get_device_registry(hass)

        # Find any device that (a) is linked to this config entry AND
        # (b) is NOT the virtual "Extended window status" device we own.
        for device in dr.devices.get_devices_for_config_entry_id(config_entry.entry_id):
            is_ours = any(
                identifier[0] == "extended_window_status"
                for identifier in device.identifiers
            )
            if not is_ours:
                _LOGGER.info(
                    "Removing stale config-entry link from physical device %s (%s)",
                    device.id,
                    device.name,
                )
                dr.async_update_device(
                    device.id, remove_config_entry_id=config_entry.entry_id
                )

        hass.config_entries.async_update_entry(config_entry, version=3)
        _LOGGER.info("Migration of %s to v3 complete", config_entry.entry_id)
        return True

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up extended window status from a config entry."""
    _LOGGER.debug("Setting up config entry: %s", entry.entry_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.debug("Unloading config entry: %s", entry.entry_id)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
