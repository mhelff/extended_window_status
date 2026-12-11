import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import selector

from .const import (
    DOMAIN,
    SENSOR_TYPE_DOUBLE,
    SENSOR_TYPE_ROTARY,
    SENSOR_TYPE_SIMPLE,
    SENSOR_TYPES_FOR,
    WINDOW_TYPE_SIMPLE,
    WINDOW_TYPE_SKYLIGHT,
    WINDOW_TYPE_SLIDING,
    WINDOW_TYPE_TILT,
    WING_NAMES,
    WINGS_MAX,
    WINGS_MIN,
)

_LOGGER = logging.getLogger(__name__)

# Sensor types that require a secondary entity
_NEEDS_SECONDARY = {SENSOR_TYPE_ROTARY, SENSOR_TYPE_DOUBLE}

# Secondary entity domain filters per sensor type
_SECONDARY_DOMAIN: dict[str, list[str] | None] = {
    SENSOR_TYPE_ROTARY: None,  # any (number / sensor)
    SENSOR_TYPE_DOUBLE: ["binary_sensor", "input_boolean"],
    SENSOR_TYPE_SIMPLE: None,
}


def _num_wings_options(window_type: str) -> list[dict]:
    lo = WINGS_MIN[window_type]
    hi = WINGS_MAX[window_type]
    return [{"label": str(n), "value": str(n)} for n in range(lo, hi + 1)]


def _sensor_type_options(window_type: str) -> list[dict]:
    return [{"label": st, "value": st} for st in SENSOR_TYPES_FOR[window_type]]


# ---------------------------------------------------------------------------
# Config Flow
# ---------------------------------------------------------------------------


class ExtendedWindowStatusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Extended window status."""

    VERSION = 4

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1 — single page: name, window type, number of wings."""
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            window_type = user_input["window_type"]
            try:
                num_wings = int(user_input["num_wings"])
            except (ValueError, TypeError):
                num_wings = 0

            if not name:
                errors[CONF_NAME] = "name_empty"
            elif window_type == WINDOW_TYPE_SLIDING:
                # Sliding doors always have exactly 2 panels — skip num_wings validation.
                self._temp_data: dict[str, Any] = {
                    CONF_NAME: name,
                    "window_type": window_type,
                    "num_wings": 2,
                    "wings": [],
                    "current_wing": 0,
                }
                return await self.async_step_wing()
            elif not (WINGS_MIN[window_type] <= num_wings <= WINGS_MAX[window_type]):
                errors["num_wings"] = "wings_out_of_range"
            else:
                self._temp_data: dict[str, Any] = {
                    CONF_NAME: name,
                    "window_type": window_type,
                    "num_wings": num_wings,
                    "wings": [],
                    "current_wing": 0,
                }
                return await self.async_step_wing()

        return self.async_show_form(
            step_id="user",
            data_schema=self._get_user_schema(),
            errors=errors,
        )

    def _get_user_schema(self, defaults: dict | None = None) -> vol.Schema:
        d = defaults or {}
        return vol.Schema(
            {
                vol.Required(CONF_NAME, default=d.get(CONF_NAME, "")): selector(
                    {"text": {}}
                ),
                vol.Required(
                    "window_type", default=d.get("window_type", WINDOW_TYPE_TILT)
                ): selector(
                    {
                        "select": {
                            "options": [
                                {"label": "simple", "value": WINDOW_TYPE_SIMPLE},
                                {"label": "tilt", "value": WINDOW_TYPE_TILT},
                                {"label": "skylight", "value": WINDOW_TYPE_SKYLIGHT},
                                {"label": "sliding", "value": WINDOW_TYPE_SLIDING},
                            ],
                            "translation_key": "window_type",
                        }
                    }
                ),
                vol.Required(
                    "num_wings", default=d.get("num_wings", "1")
                ): selector(
                    {
                        "select": {
                            "options": [
                                {"label": "1", "value": "1"},
                                {"label": "2", "value": "2"},
                                {"label": "3", "value": "3"},
                            ]
                        }
                    }
                ),
            }
        )

    async def async_step_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Per-wing step: sensor type + entities on one page."""
        errors: dict[str, str] = {}
        wing_idx: int = self._temp_data["current_wing"]
        num_wings: int = self._temp_data["num_wings"]
        window_type: str = self._temp_data["window_type"]

        if user_input is not None:
            sensor_type = user_input["sensor_type"]
            primary = user_input["primary_entity"]
            secondary = user_input.get("secondary_entity") or None

            if sensor_type in _NEEDS_SECONDARY and not secondary:
                errors["secondary_entity"] = "secondary_required"
            else:
                self._temp_data["wings"].append(
                    {
                        "sensor_type": sensor_type,
                        "primary_entity": primary,
                        "secondary_entity": secondary,
                    }
                )
                wing_idx += 1
                self._temp_data["current_wing"] = wing_idx
                if wing_idx >= num_wings:
                    # Abort if any primary entity is already used in another entry
                    new_primaries = {
                        w["primary_entity"] for w in self._temp_data["wings"]
                    }
                    for existing in self._async_current_entries():
                        existing_data = {**existing.data, **existing.options}
                        existing_primaries = {
                            w["primary_entity"]
                            for w in existing_data.get("wings", [])
                        }
                        if new_primaries & existing_primaries:
                            return self.async_abort(reason="already_configured")
                    return self.async_create_entry(
                        title=self._temp_data[CONF_NAME],
                        data={
                            CONF_NAME: self._temp_data[CONF_NAME],
                            "window_type": window_type,
                            "wings": self._temp_data["wings"],
                        },
                    )
                return await self.async_step_wing()

        return self.async_show_form(
            step_id="wing",
            data_schema=self._get_wing_schema(window_type),
            errors=errors,
            description_placeholders={
                "num": str(wing_idx + 1),
                "total": str(num_wings),
                "wing_name": WING_NAMES.get(num_wings, [""])[wing_idx] if num_wings in WING_NAMES else str(wing_idx + 1),
            },
        )

    def _get_wing_schema(
        self, window_type: str, defaults: dict | None = None
    ) -> vol.Schema:
        d = defaults or {}
        default_type = SENSOR_TYPES_FOR[window_type][0]
        schema = vol.Schema(
            {
                vol.Required(
                    "sensor_type", default=d.get("sensor_type", default_type)
                ): selector(
                    {
                        "select": {
                            "options": [
                                {"label": st, "value": st}
                                for st in SENSOR_TYPES_FOR[window_type]
                            ],
                            "translation_key": "sensor_type",
                        }
                    }
                ),
                vol.Required(
                    "primary_entity", default=d.get("primary_entity")
                ): selector(
                    {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
                ),
            }
        )
        # Only add secondary_entity field when sensor types that need it are available.
        needs_secondary = any(
            st in _NEEDS_SECONDARY for st in SENSOR_TYPES_FOR[window_type]
        )
        if needs_secondary:
            schema = schema.extend(
                {
                    vol.Optional(
                        "secondary_entity", default=d.get("secondary_entity")
                    ): selector({"entity": {}}),
                }
            )
        return schema

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return ExtendedWindowStatusOptionsFlow(config_entry)


# ---------------------------------------------------------------------------
# Options Flow
# ---------------------------------------------------------------------------


class ExtendedWindowStatusOptionsFlow(OptionsFlow):
    """Handle options flow for Extended window status."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        super().__init__()
        _LOGGER.debug("Initialized options flow for %s", config_entry.entry_id)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1 — same single page as config flow."""
        errors: dict[str, str] = {}
        current: dict[str, Any] = {**self.config_entry.data, **self.config_entry.options}
        existing_wings: list[dict] = current.get("wings", [])

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            window_type = user_input["window_type"]
            try:
                num_wings = int(user_input["num_wings"])
            except (ValueError, TypeError):
                num_wings = 0

            if not name:
                errors[CONF_NAME] = "name_empty"
            elif window_type == WINDOW_TYPE_SLIDING:
                # Sliding doors always have exactly 2 panels.
                self._temp_data: dict[str, Any] = {
                    CONF_NAME: name,
                    "window_type": window_type,
                    "num_wings": 2,
                    "wings": [],
                    "current_wing": 0,
                    "existing_wings": existing_wings,
                }
                return await self.async_step_wing()
            elif not (WINGS_MIN[window_type] <= num_wings <= WINGS_MAX[window_type]):
                errors["num_wings"] = "wings_out_of_range"
            else:
                self._temp_data: dict[str, Any] = {
                    CONF_NAME: name,
                    "window_type": window_type,
                    "num_wings": num_wings,
                    "wings": [],
                    "current_wing": 0,
                    "existing_wings": existing_wings,
                }
                return await self.async_step_wing()

        defaults = {
            CONF_NAME: current.get(CONF_NAME, ""),
            "window_type": current.get("window_type", WINDOW_TYPE_TILT),
            "num_wings": str(len(existing_wings) or 1),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=ExtendedWindowStatusConfigFlow._get_user_schema(self, defaults),
            errors=errors,
        )

    async def async_step_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Per-wing re-configuration, pre-filled with existing values."""
        errors: dict[str, str] = {}
        wing_idx: int = self._temp_data["current_wing"]
        num_wings: int = self._temp_data["num_wings"]
        window_type: str = self._temp_data["window_type"]
        existing: list[dict] = self._temp_data.get("existing_wings", [])

        if user_input is not None:
            sensor_type = user_input["sensor_type"]
            secondary = user_input.get("secondary_entity") or None
            if sensor_type in _NEEDS_SECONDARY and not secondary:
                errors["secondary_entity"] = "secondary_required"
            else:
                self._temp_data["wings"].append(
                    {
                        "sensor_type": sensor_type,
                        "primary_entity": user_input["primary_entity"],
                        "secondary_entity": secondary,
                    }
                )
                wing_idx += 1
                self._temp_data["current_wing"] = wing_idx
                if wing_idx >= num_wings:
                    return self.async_create_entry(
                        title=self._temp_data[CONF_NAME],
                        data={
                            CONF_NAME: self._temp_data[CONF_NAME],
                            "window_type": window_type,
                            "wings": self._temp_data["wings"],
                        },
                    )
                return await self.async_step_wing()

        # Pre-fill from existing wing at this index (if available)
        defaults = existing[wing_idx] if wing_idx < len(existing) else {}
        return self.async_show_form(
            step_id="wing",
            data_schema=ExtendedWindowStatusConfigFlow._get_wing_schema(
                self, window_type, defaults
            ),
            errors=errors,
            description_placeholders={
                "num": str(wing_idx + 1),
                "total": str(num_wings),
                "wing_name": WING_NAMES.get(num_wings, [""])[wing_idx] if num_wings in WING_NAMES else str(wing_idx + 1),
            },
        )
