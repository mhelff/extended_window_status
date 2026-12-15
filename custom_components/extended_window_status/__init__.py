import json
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import async_get as async_get_device_registry

from .const import (
    DOMAIN,
    MODE_ROTARY_TILT,
    SENSOR_TYPE_DOUBLE,
    SENSOR_TYPE_ROTARY,
    WINDOW_TYPE_TILT,
    WING_NAMES,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Frontend modules loaded on every page: custom icon set and the config-flow assistant
_FRONTEND_FILES = ("icons.js", "config-flow-assist.js")


def _version() -> str:
    """Return the integration version (cache-buster for the frontend modules)."""
    try:
        manifest = json.loads(
            (Path(__file__).parent / "manifest.json").read_text()
        )
        return str(manifest.get("version", "0"))
    except Exception:  # noqa: BLE001
        return "0"


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the extwindow icon set and the config-flow assistant as frontend modules."""
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            url_path=f"/{DOMAIN}/{name}",
            path=str(Path(__file__).parent / name),
            cache_headers=False,
        )
        for name in _FRONTEND_FILES
    ])
    version = _version()
    for name in _FRONTEND_FILES:
        url = f"/{DOMAIN}/{name}?v={version}"
        add_extra_js_url(hass, url)
        _LOGGER.debug("Registered frontend module %s", url)
    return True


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Migrate config entries to the current version."""

    if config_entry.version == 1:
        _LOGGER.info("Migrating %s: v1 → v4", config_entry.entry_id)
        new_data = dict(config_entry.data)
        dr = async_get_device_registry(hass)

        device_id = new_data.pop("device_id", None)
        if device_id:
            device = dr.async_get(device_id)
            if device:
                new_data[CONF_NAME] = device.name_by_user or device.name or "Window"
                dr.async_update_device(
                    device_id, remove_config_entry_id=config_entry.entry_id
                )

        if CONF_NAME not in new_data:
            new_data[CONF_NAME] = new_data.pop("device_name", "Window")
        else:
            new_data.pop("device_name", None)

        base_entity = new_data.pop("base_entity", "")
        second_entity = new_data.pop("second_entity", "")
        mode = new_data.pop("mode", MODE_ROTARY_TILT)
        sensor_type = SENSOR_TYPE_ROTARY if mode == MODE_ROTARY_TILT else SENSOR_TYPE_DOUBLE

        new_data["window_type"] = WINDOW_TYPE_TILT
        new_data["wings"] = [
            {
                "sensor_type": sensor_type,
                "primary_entity": base_entity,
                "secondary_entity": second_entity,
            }
        ]
        # Preserve old unique_id format so entity registry entries survive
        new_data["_uid_base"] = f"{base_entity}_{second_entity}_{mode}"

        hass.config_entries.async_update_entry(config_entry, data=new_data, version=4)
        _LOGGER.info("Migration %s → v4 done, name=%s", config_entry.entry_id, new_data[CONF_NAME])
        return True

    if config_entry.version in (2, 3):
        _LOGGER.info("Migrating %s: v%d → v4", config_entry.entry_id, config_entry.version)
        new_data = dict(config_entry.data)
        dr = async_get_device_registry(hass)

        # Clean up stale physical-device associations (from v1 attachment)
        for device in dr.devices.get_devices_for_config_entry_id(config_entry.entry_id):
            is_ours = any(
                identifier[0] == "extended_window_status"
                for identifier in device.identifiers
            )
            if not is_ours:
                _LOGGER.info(
                    "Removing stale config-entry link from %s (%s)",
                    device.id,
                    device.name,
                )
                dr.async_update_device(
                    device.id, remove_config_entry_id=config_entry.entry_id
                )

        # Convert flat V3 layout → new wings list
        base_entity = new_data.pop("base_entity", "")
        second_entity = new_data.pop("second_entity", "")
        mode = new_data.pop("mode", MODE_ROTARY_TILT)
        sensor_type = SENSOR_TYPE_ROTARY if mode == MODE_ROTARY_TILT else SENSOR_TYPE_DOUBLE

        new_data["window_type"] = WINDOW_TYPE_TILT
        new_data["wings"] = [
            {
                "sensor_type": sensor_type,
                "primary_entity": base_entity,
                "secondary_entity": second_entity,
            }
        ]
        new_data["_uid_base"] = f"{base_entity}_{second_entity}_{mode}"
        new_data.pop("device_name", None)

        hass.config_entries.async_update_entry(config_entry, data=new_data, version=4)
        _LOGGER.info("Migration %s → v4 done", config_entry.entry_id)
        return True

    _LOGGER.warning(
        "Cannot migrate config entry %s from version %d (downgrade?)",
        config_entry.entry_id,
        config_entry.version,
    )
    return False


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up extended window status from a config entry."""
    _LOGGER.debug("Setting up config entry: %s", entry.entry_id)

    data = {**entry.data, **entry.options}
    uid_base: str = data.get("_uid_base") or entry.entry_id
    wings: list = data.get("wings", [])
    num_wings = len(wings)
    wing_names = WING_NAMES.get(num_wings, [str(i + 1) for i in range(num_wings)])

    # Build the set of unique IDs that belong to the current configuration.
    expected_uids: set[str] = {
        f"{DOMAIN}_{uid_base}",         # ExtendedWindowStatus sensor
        f"{DOMAIN}_{uid_base}_binary",   # BinarySensor
    }
    if num_wings > 1:
        for name in wing_names:
            expected_uids.add(f"{DOMAIN}_{uid_base}_wing_{name}")

    # Remove orphaned wing entities left over from a previous configuration
    # (e.g. after reducing wing count from 3 to 2).
    entity_reg = er.async_get(hass)
    for entity_entry in er.async_entries_for_config_entry(entity_reg, entry.entry_id):
        if entity_entry.unique_id not in expected_uids:
            _LOGGER.debug(
                "Removing stale entity %s (uid=%s)",
                entity_entry.entity_id,
                entity_entry.unique_id,
            )
            entity_reg.async_remove(entity_entry.entity_id)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Reload the entry whenever options are updated so entities pick up the new config.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.debug("Unloading config entry: %s", entry.entry_id)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
