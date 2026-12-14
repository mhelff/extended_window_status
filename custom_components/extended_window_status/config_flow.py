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

# Translated labels for wing positions (used in description_placeholders)
_WING_LABELS: dict[str, dict[str, str]] = {
    "left":   {"de": "links",   "fr": "gauche", "en": "left"},
    "right":  {"de": "rechts",  "fr": "droite", "en": "right"},
    "center": {"de": "mitte",   "fr": "centre", "en": "center"},
}


def _wing_label(hass: Any, name: str) -> str:
    """Return wing name translated into the current HA language."""
    lang = (getattr(getattr(hass, "config", None), "language", None) or "en")[:2].lower()
    return _WING_LABELS.get(name, {}).get(lang) or _WING_LABELS.get(name, {}).get("en", name)


# ---------------------------------------------------------------------------
# Shared schema helpers
# ---------------------------------------------------------------------------


def _type_schema(defaults: dict | None = None) -> vol.Schema:
    """Step 1: window / door type only."""
    d = defaults or {}
    return vol.Schema(
        {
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


def _name_schema(defaults: dict | None = None) -> vol.Schema:
    """Last step: entry name, pre-filled from the first sensor."""
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=d.get(CONF_NAME, "")): selector({"text": {}}),
        }
    )


def _num_wings_schema(window_type: str, defaults: dict | None = None) -> vol.Schema:
    """Panel count (simple / tilt only)."""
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


def _simple_wing_schema(defaults: dict | None = None) -> vol.Schema:
    """Per-wing step for simple windows: just one contact sensor, no sensor type."""
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                "primary_entity", default=d.get("primary_entity")
            ): selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}}),
        }
    )


def _wing_schema(window_type: str, defaults: dict | None = None) -> vol.Schema:
    """Per-wing step: sensor type + entities (tilt windows only)."""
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
    """Skylight: open/close contact + rotation sensor (always rotary)."""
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
    """Sliding door: left + right panel sensor (always simple_binary)."""
    d = defaults or {}
    entity_sel = selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}})
    return vol.Schema(
        {
            vol.Required("left_entity", default=d.get("left_entity")): entity_sel,
            vol.Required("right_entity", default=d.get("right_entity")): entity_sel,
        }
    )


def _init_temp(
    window_type: str, num_wings: int, existing_wings: list | None = None
) -> dict[str, Any]:
    return {
        "window_type": window_type,
        "num_wings": num_wings,
        "wings": [],
        "current_wing": 0,
        "existing_wings": existing_wings or [],
    }


def _wing_placeholders(hass: Any, num_wings: int, wing_idx: int) -> dict[str, str]:
    placeholders: dict[str, str] = {
        "num": str(wing_idx + 1),
        "total": str(num_wings),
    }
    # Only include wing_name for multi-wing windows (left / right / center).
    # Single-wing windows have no meaningful label.
    if num_wings > 1 and num_wings in WING_NAMES:
        raw = WING_NAMES[num_wings][wing_idx]
        placeholders["wing_name"] = _wing_label(hass, raw)
    return placeholders


def _entity_suggested_name(hass: Any, entity_id: str) -> str:
    """Return a friendly name for entity_id, or a title-cased fallback."""
    state = hass.states.get(entity_id)
    if state:
        fname = state.attributes.get("friendly_name", "")
        if fname:
            return fname
    return entity_id.split(".")[-1].replace("_", " ").title()


# ---------------------------------------------------------------------------
# Config Flow
# ---------------------------------------------------------------------------


class ExtendedWindowStatusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Extended window status."""

    VERSION = 4

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select window / door type."""
        if user_input is not None:
            window_type = user_input["window_type"]
            self._temp_data: dict[str, Any] = _init_temp(window_type, 0)
            if window_type == WINDOW_TYPE_SLIDING:
                self._temp_data["num_wings"] = 2
                return await self.async_step_sliding()
            if window_type == WINDOW_TYPE_SKYLIGHT:
                self._temp_data["num_wings"] = 1
                return await self.async_step_skylight()
            return await self.async_step_num_wings()
        return self.async_show_form(step_id="user", data_schema=_type_schema())

    async def async_step_skylight(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Skylight: binary contact + rotation sensor."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._temp_data["wings"] = [
                {
                    "sensor_type": SENSOR_TYPE_ROTARY,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": user_input["secondary_entity"],
                }
            ]
            return await self.async_step_name()
        return self.async_show_form(
            step_id="skylight", data_schema=_skylight_schema(), errors=errors
        )

    async def async_step_sliding(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sliding door: two binary sensors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            left = user_input["left_entity"]
            right = user_input["right_entity"]
            self._temp_data["wings"] = [
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left, "secondary_entity": None},
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
            ]
            return await self.async_step_name()
        return self.async_show_form(
            step_id="sliding", data_schema=_sliding_schema(), errors=errors
        )

    async def async_step_num_wings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Number of independently opening panels."""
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
                if window_type == WINDOW_TYPE_SIMPLE:
                    return await self.async_step_simple_wing()
                return await self.async_step_wing()
        return self.async_show_form(
            step_id="num_wings",
            data_schema=_num_wings_schema(window_type),
            errors=errors,
            description_placeholders={"window_type": window_type},
        )

    async def async_step_simple_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """One contact sensor per wing — simple windows only."""
        errors: dict[str, str] = {}
        wing_idx: int = self._temp_data["current_wing"]
        num_wings: int = self._temp_data["num_wings"]
        if user_input is not None:
            self._temp_data["wings"].append(
                {
                    "sensor_type": SENSOR_TYPE_SIMPLE,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": None,
                }
            )
            wing_idx += 1
            self._temp_data["current_wing"] = wing_idx
            if wing_idx >= num_wings:
                return await self.async_step_name()
            return await self.async_step_simple_wing()
        return self.async_show_form(
            step_id="simple_wing",
            data_schema=_simple_wing_schema(),
            errors=errors,
            description_placeholders=_wing_placeholders(self.hass, num_wings, wing_idx),
        )

    async def async_step_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sensor type and entity(ies) for one wing — tilt windows only."""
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
                    return await self.async_step_name()
                return await self.async_step_wing()
        return self.async_show_form(
            step_id="wing",
            data_schema=_wing_schema(window_type),
            errors=errors,
            description_placeholders=_wing_placeholders(self.hass, num_wings, wing_idx),
        )

    async def async_step_name(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm / edit entry name, pre-filled from the first sensor."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                new_primaries = {w["primary_entity"] for w in self._temp_data["wings"]}
                for existing in self._async_current_entries():
                    existing_data = {**existing.data, **existing.options}
                    if new_primaries & {
                        w["primary_entity"] for w in existing_data.get("wings", [])
                    }:
                        return self.async_abort(reason="already_configured")
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_NAME: name,
                        "window_type": self._temp_data["window_type"],
                        "wings": self._temp_data["wings"],
                    },
                )
        suggested = _entity_suggested_name(
            self.hass, self._temp_data["wings"][0]["primary_entity"]
        )
        return self.async_show_form(
            step_id="name",
            data_schema=_name_schema({CONF_NAME: suggested}),
            errors=errors,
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

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select window / door type."""
        current: dict[str, Any] = {**self.config_entry.data, **self.config_entry.options}
        existing_wings: list[dict] = current.get("wings", [])
        if user_input is not None:
            window_type = user_input["window_type"]
            self._temp_data: dict[str, Any] = _init_temp(window_type, 0, existing_wings)
            self._temp_data["existing_name"] = current.get(CONF_NAME, "")
            if window_type == WINDOW_TYPE_SLIDING:
                self._temp_data["num_wings"] = 2
                return await self.async_step_sliding()
            if window_type == WINDOW_TYPE_SKYLIGHT:
                self._temp_data["num_wings"] = 1
                return await self.async_step_skylight()
            return await self.async_step_num_wings()
        defaults = {"window_type": current.get("window_type", WINDOW_TYPE_TILT)}
        return self.async_show_form(step_id="init", data_schema=_type_schema(defaults))

    async def async_step_skylight(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Skylight: binary contact + rotation sensor."""
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            self._temp_data["wings"] = [
                {
                    "sensor_type": SENSOR_TYPE_ROTARY,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": user_input["secondary_entity"],
                }
            ]
            return await self.async_step_name()
        defaults = {}
        if existing:
            defaults["primary_entity"] = existing[0].get("primary_entity")
            defaults["secondary_entity"] = existing[0].get("secondary_entity")
        return self.async_show_form(
            step_id="skylight", data_schema=_skylight_schema(defaults), errors=errors
        )

    async def async_step_sliding(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sliding door: two binary sensors."""
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            left = user_input["left_entity"]
            right = user_input["right_entity"]
            self._temp_data["wings"] = [
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left, "secondary_entity": None},
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
            ]
            return await self.async_step_name()
        defaults = {}
        if len(existing) >= 2:
            defaults["left_entity"] = existing[0]["primary_entity"]
            defaults["right_entity"] = existing[1]["primary_entity"]
        return self.async_show_form(
            step_id="sliding", data_schema=_sliding_schema(defaults), errors=errors
        )

    async def async_step_num_wings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Number of independently opening panels."""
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
                if window_type == WINDOW_TYPE_SIMPLE:
                    return await self.async_step_simple_wing()
                return await self.async_step_wing()
        defaults = {"num_wings": str(len(existing_wings) or WINGS_MIN[window_type])}
        return self.async_show_form(
            step_id="num_wings",
            data_schema=_num_wings_schema(window_type, defaults),
            errors=errors,
            description_placeholders={"window_type": window_type},
        )

    async def async_step_simple_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """One contact sensor per wing — simple windows only."""
        errors: dict[str, str] = {}
        wing_idx: int = self._temp_data["current_wing"]
        num_wings: int = self._temp_data["num_wings"]
        existing: list[dict] = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            self._temp_data["wings"].append(
                {
                    "sensor_type": SENSOR_TYPE_SIMPLE,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": None,
                }
            )
            wing_idx += 1
            self._temp_data["current_wing"] = wing_idx
            if wing_idx >= num_wings:
                return await self.async_step_name()
            return await self.async_step_simple_wing()
        defaults = (
            {"primary_entity": existing[wing_idx]["primary_entity"]}
            if wing_idx < len(existing)
            else {}
        )
        return self.async_show_form(
            step_id="simple_wing",
            data_schema=_simple_wing_schema(defaults),
            errors=errors,
            description_placeholders=_wing_placeholders(self.hass, num_wings, wing_idx),
        )

    async def async_step_wing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sensor type and entity(ies) for one wing — tilt windows only."""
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
                    return await self.async_step_name()
                return await self.async_step_wing()
        defaults = existing[wing_idx] if wing_idx < len(existing) else {}
        return self.async_show_form(
            step_id="wing",
            data_schema=_wing_schema(window_type, defaults),
            errors=errors,
            description_placeholders=_wing_placeholders(self.hass, num_wings, wing_idx),
        )

    async def async_step_name(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm / edit the entry name."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_NAME: name,
                        "window_type": self._temp_data["window_type"],
                        "wings": self._temp_data["wings"],
                    },
                )
        name_default = self._temp_data.get("existing_name", "")
        if not name_default:
            wings = self._temp_data.get("wings", [])
            if wings:
                name_default = _entity_suggested_name(
                    self.hass, wings[0]["primary_entity"]
                )
        return self.async_show_form(
            step_id="name",
            data_schema=_name_schema({CONF_NAME: name_default}),
            errors=errors,
        )
