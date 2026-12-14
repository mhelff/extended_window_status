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


# ---------------------------------------------------------------------------
# Shared schema helpers
# ---------------------------------------------------------------------------


def _user_schema(defaults: dict | None = None) -> vol.Schema:
    """Step 1: name + window type only."""
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=d.get(CONF_NAME, "")): selector({"text": {}}),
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
        }
    )


def _num_wings_schema(window_type: str, defaults: dict | None = None) -> vol.Schema:
    """Step 2 (simple / tilt only): number of panels."""
    d = defaults or {}
    lo = WINGS_MIN[window_type]
    hi = WINGS_MAX[window_type]
    return vol.Schema(
        {
            vol.Required(
                "num_wings", default=d.get("num_wings", str(lo))
            ): selector(
                {
                    "select": {
                        "options": [
                            {"label": str(n), "value": str(n)} for n in range(lo, hi + 1)
                        ]
                    }
                }
            ),
        }
    )


def _wing_schema(window_type: str, defaults: dict | None = None) -> vol.Schema:
    """Per-wing step: sensor type + entities (simple / tilt windows)."""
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
            ): selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}}),
        }
    )
    if any(st in _NEEDS_SECONDARY for st in SENSOR_TYPES_FOR[window_type]):
        schema = schema.extend(
            {
                vol.Optional(
                    "secondary_entity", default=d.get("secondary_entity")
                ): selector({"entity": {}}),
            }
        )
    return schema


def _skylight_schema(defaults: dict | None = None) -> vol.Schema:
    """Single-page skylight: open/close contact + rotation sensor (always rotary)."""
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                "primary_entity", default=d.get("primary_entity")
            ): selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}}),
            vol.Required(
                "secondary_entity", default=d.get("secondary_entity")
            ): selector({"entity": {}}),
        }
    )


def _sliding_schema(defaults: dict | None = None) -> vol.Schema:
    """Single-page sliding door: left + right panel sensor (always simple_binary)."""
    d = defaults or {}
    entity_sel = selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}})
    return vol.Schema(
        {
            vol.Required("left_entity", default=d.get("left_entity")): entity_sel,
            vol.Required("right_entity", default=d.get("right_entity")): entity_sel,
        }
    )


def _init_temp(
    name: str, window_type: str, num_wings: int, existing_wings: list | None = None
) -> dict[str, Any]:
    return {
        CONF_NAME: name,
        "window_type": window_type,
        "num_wings": num_wings,
        "wings": [],
        "current_wing": 0,
        "existing_wings": existing_wings or [],
    }


def _wing_placeholders(num_wings: int, wing_idx: int) -> dict[str, str]:
    return {
        "num": str(wing_idx + 1),
        "total": str(num_wings),
        "wing_name": (
            WING_NAMES[num_wings][wing_idx]
            if num_wings in WING_NAMES
            else str(wing_idx + 1)
        ),
    }


# ---------------------------------------------------------------------------
# Config Flow
# ---------------------------------------------------------------------------


class ExtendedWindowStatusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Extended window status."""

    VERSION = 4

    # -- Step 1: name + type -------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name and window / door type."""
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            window_type = user_input["window_type"]

            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                self._temp_data: dict[str, Any] = _init_temp(name, window_type, 0)
                if window_type == WINDOW_TYPE_SLIDING:
                    self._temp_data["num_wings"] = 2
                    return await self.async_step_sliding()
                if window_type == WINDOW_TYPE_SKYLIGHT:
                    self._temp_data["num_wings"] = 1
                    return await self.async_step_skylight()
                return await self.async_step_num_wings()

        return self.async_show_form(
            step_id="user",
            data_schema=_user_schema(),
            errors=errors,
        )

    # -- Skylight: open/close + rotation (single page) -----------------------

    async def async_step_skylight(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Skylight: binary contact + rotation sensor, sensor type always rotary."""
        errors: dict[str, str] = {}

        if user_input is not None:
            primary = user_input["primary_entity"]
            secondary = user_input["secondary_entity"]
            for existing in self._async_current_entries():
                existing_data = {**existing.data, **existing.options}
                if primary in {
                    w["primary_entity"] for w in existing_data.get("wings", [])
                }:
                    return self.async_abort(reason="already_configured")
            return self.async_create_entry(
                title=self._temp_data[CONF_NAME],
                data={
                    CONF_NAME: self._temp_data[CONF_NAME],
                    "window_type": WINDOW_TYPE_SKYLIGHT,
                    "wings": [
                        {
                            "sensor_type": SENSOR_TYPE_ROTARY,
                            "primary_entity": primary,
                            "secondary_entity": secondary,
                        }
                    ],
                },
            )

        return self.async_show_form(
            step_id="skylight",
            data_schema=_skylight_schema(),
            errors=errors,
        )

    # -- Sliding door: left + right panel (single page) ----------------------

    async def async_step_sliding(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sliding door: two binary sensors, sensor type always simple_binary."""
        errors: dict[str, str] = {}

        if user_input is not None:
            left = user_input["left_entity"]
            right = user_input["right_entity"]
            for existing in self._async_current_entries():
                existing_data = {**existing.data, **existing.options}
                if {left, right} & {
                    w["primary_entity"] for w in existing_data.get("wings", [])
                }:
                    return self.async_abort(reason="already_configured")
            return self.async_create_entry(
                title=self._temp_data[CONF_NAME],
                data={
                    CONF_NAME: self._temp_data[CONF_NAME],
                    "window_type": WINDOW_TYPE_SLIDING,
                    "wings": [
                        {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left, "secondary_entity": None},
                        {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
                    ],
                },
            )

        return self.async_show_form(
            step_id="sliding",
            data_schema=_sliding_schema(),
            errors=errors,
        )

    # -- Step 2: panel count (simple / tilt only) ----------------------------

    async def async_step_num_wings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Number of independently opening panels (simple / tilt only)."""
        errors: dict[str, str] = {}
        window_type: str = self._temp_data["window_type"]

        if user_input is not None:
            try:
                num_wings = int(user_input["num_wings"])
            except (ValueError, TypeError):
                num_wings = 0

            if not (WINGS_MIN[window_type] <= num_wings <= WINGS_MAX[window_type]):
                errors["num_wings"] = "wings_out_of_range"
            else:
                self._temp_data["num_wings"] = num_wings
                return await self.async_step_wing()

        return self.async_show_form(
            step_id="num_wings",
            data_schema=_num_wings_schema(window_type),
            errors=errors,
            description_placeholders={"window_type": window_type},
        )

    # -- Step 3+: per-wing sensor config (simple / tilt only) ----------------

    async def async_step_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sensor type and entity(ies) for one wing / panel."""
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
                    new_primaries = {w["primary_entity"] for w in self._temp_data["wings"]}
                    for existing in self._async_current_entries():
                        existing_data = {**existing.data, **existing.options}
                        if new_primaries & {
                            w["primary_entity"]
                            for w in existing_data.get("wings", [])
                        }:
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
            data_schema=_wing_schema(window_type),
            errors=errors,
            description_placeholders=_wing_placeholders(num_wings, wing_idx),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ExtendedWindowStatusOptionsFlow(config_entry)


# ---------------------------------------------------------------------------
# Options Flow
# ---------------------------------------------------------------------------


class ExtendedWindowStatusOptionsFlow(OptionsFlow):
    """Handle options flow for Extended window status."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        super().__init__()
        _LOGGER.debug("Initialized options flow for %s", config_entry.entry_id)

    # -- Step 1: name + type -------------------------------------------------

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name and window / door type."""
        errors: dict[str, str] = {}
        current: dict[str, Any] = {**self.config_entry.data, **self.config_entry.options}
        existing_wings: list[dict] = current.get("wings", [])

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            window_type = user_input["window_type"]

            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                self._temp_data: dict[str, Any] = _init_temp(name, window_type, 0, existing_wings)
                if window_type == WINDOW_TYPE_SLIDING:
                    self._temp_data["num_wings"] = 2
                    return await self.async_step_sliding()
                if window_type == WINDOW_TYPE_SKYLIGHT:
                    self._temp_data["num_wings"] = 1
                    return await self.async_step_skylight()
                return await self.async_step_num_wings()

        defaults = {
            CONF_NAME: current.get(CONF_NAME, ""),
            "window_type": current.get("window_type", WINDOW_TYPE_TILT),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=_user_schema(defaults),
            errors=errors,
        )

    # -- Skylight: open/close + rotation (single page) -----------------------

    async def async_step_skylight(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Skylight: binary contact + rotation sensor, sensor type always rotary."""
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])

        if user_input is not None:
            return self.async_create_entry(
                title=self._temp_data[CONF_NAME],
                data={
                    CONF_NAME: self._temp_data[CONF_NAME],
                    "window_type": WINDOW_TYPE_SKYLIGHT,
                    "wings": [
                        {
                            "sensor_type": SENSOR_TYPE_ROTARY,
                            "primary_entity": user_input["primary_entity"],
                            "secondary_entity": user_input["secondary_entity"],
                        }
                    ],
                },
            )

        defaults = {}
        if existing:
            defaults["primary_entity"] = existing[0].get("primary_entity")
            defaults["secondary_entity"] = existing[0].get("secondary_entity")
        return self.async_show_form(
            step_id="skylight",
            data_schema=_skylight_schema(defaults),
            errors=errors,
        )

    # -- Sliding door: left + right panel (single page) ----------------------

    async def async_step_sliding(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sliding door: two binary sensors, sensor type always simple_binary."""
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])

        if user_input is not None:
            left = user_input["left_entity"]
            right = user_input["right_entity"]
            return self.async_create_entry(
                title=self._temp_data[CONF_NAME],
                data={
                    CONF_NAME: self._temp_data[CONF_NAME],
                    "window_type": WINDOW_TYPE_SLIDING,
                    "wings": [
                        {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left, "secondary_entity": None},
                        {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
                    ],
                },
            )

        defaults = {}
        if len(existing) >= 2:
            defaults["left_entity"] = existing[0]["primary_entity"]
            defaults["right_entity"] = existing[1]["primary_entity"]
        return self.async_show_form(
            step_id="sliding",
            data_schema=_sliding_schema(defaults),
            errors=errors,
        )

    # -- Step 2: panel count (simple / tilt only) ----------------------------

    async def async_step_num_wings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Number of independently opening panels (simple / tilt only)."""
        errors: dict[str, str] = {}
        window_type: str = self._temp_data["window_type"]
        existing_wings: list[dict] = self._temp_data.get("existing_wings", [])

        if user_input is not None:
            try:
                num_wings = int(user_input["num_wings"])
            except (ValueError, TypeError):
                num_wings = 0

            if not (WINGS_MIN[window_type] <= num_wings <= WINGS_MAX[window_type]):
                errors["num_wings"] = "wings_out_of_range"
            else:
                self._temp_data["num_wings"] = num_wings
                return await self.async_step_wing()

        defaults = {"num_wings": str(len(existing_wings) or WINGS_MIN[window_type])}
        return self.async_show_form(
            step_id="num_wings",
            data_schema=_num_wings_schema(window_type, defaults),
            errors=errors,
            description_placeholders={"window_type": window_type},
        )

    # -- Step 3+: per-wing sensor config (simple / tilt only) ----------------

    async def async_step_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sensor type and entity(ies) for one wing / panel."""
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

        defaults = existing[wing_idx] if wing_idx < len(existing) else {}
        return self.async_show_form(
            step_id="wing",
            data_schema=_wing_schema(window_type, defaults),
            errors=errors,
            description_placeholders=_wing_placeholders(num_wings, wing_idx),
        )
