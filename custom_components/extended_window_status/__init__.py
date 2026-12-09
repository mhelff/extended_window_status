import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import async_get as async_get_device_registry

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Migrate V1 entries (device_id + device_name) to V2 (name only)."""
    if config_entry.version == 1:
        _LOGGER.info(
            "Migrating config entry %s from version 1 to 2", config_entry.entry_id
        )
        new_data = dict(config_entry.data)

        # Try to resolve a human-readable name from the old device_id
        device_id = new_data.pop("device_id", None)
        if device_id:
            dr = async_get_device_registry(hass)
            device = dr.async_get(device_id)
            if device:
                new_data[CONF_NAME] = device.name_by_user or device.name or "Window"

        # Fall back to the previously stored device_name
        if CONF_NAME not in new_data:
            new_data[CONF_NAME] = new_data.get("device_name", "Window")

        new_data.pop("device_name", None)

        hass.config_entries.async_update_entry(
            config_entry, data=new_data, version=2
        )
        _LOGGER.info(
            "Migration of %s complete, name=%s", config_entry.entry_id, new_data[CONF_NAME]
        )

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
