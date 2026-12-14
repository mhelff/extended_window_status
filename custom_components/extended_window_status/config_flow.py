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

_NEEDS_SECONDARY = {SENSOR_TYPE_ROTARY, SENSOR_TYPE_DOUBLE}

_WING_LABELS: dict[str, dict[str, str]] = {
    "left":   {"de": "links",   "fr": "gauche", "en": "left"},
    "right":  {"de": "rechts",  "fr": "droite", "en": "right"},
    "center": {"de": "mitte",   "fr": "centre", "en": "center"},
}


def _wing_label(hass: Any, name: str) -> str:
    lang = (getattr(getattr(hass, "config", None), "language", None) or "en")[:2].lower()
    return _WING_LABELS.get(name, {}).get(lang) or _WING_LABELS.get(name, {}).get("en", name)


# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------

def _type_schema(defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema({
        vol.Required("window_type", default=d.get("window_type", WINDOW_TYPE_TILT)): selector({
            "select": {
                "options": [
                    {"label": "simple", "value": WINDOW_TYPE_SIMPLE},
                    {"label": "tilt",   "value": WINDOW_TYPE_TILT},
                    {"label": "skylight", "value": WINDOW_TYPE_SKYLIGHT},
                    {"label": "sliding",  "value": WINDOW_TYPE_SLIDING},
                ],
                "translation_key": "window_type",
            }
        }),
    })


def _name_schema(defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema({
        vol.Required(CONF_NAME, default=d.get(CONF_NAME, "")): selector({"text": {}}),
    })


def _num_wings_schema(window_type: str, defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    lo, hi = WINGS_MIN[window_type], WINGS_MAX[window_type]
    return vol.Schema({
        vol.Required("num_wings", default=d.get("num_wings", str(lo))): selector({
            "select": {"options": [{"label": str(n), "value": str(n)} for n in range(lo, hi + 1)]}
        }),
    })


def _skylight_schema(defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema({
        vol.Required("primary_entity", default=d.get("primary_entity")): selector(
            {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
        ),
        vol.Required("secondary_entity", default=d.get("secondary_entity")): selector({"entity": {}}),
        vol.Required("angle_closed", default=d.get("angle_closed", 0)): selector({
            "number": {"min": -360, "max": 360, "step": 1, "mode": "box", "unit_of_measurement": "°"}
        }),
        vol.Required("angle_open", default=d.get("angle_open", 200)): selector({
            "number": {"min": -360, "max": 360, "step": 1, "mode": "box", "unit_of_measurement": "°"}
        }),
    })


def _sliding_schema(defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    sel = selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}})
    return vol.Schema({
        vol.Required("left_entity",  default=d.get("left_entity")):  sel,
        vol.Required("right_entity", default=d.get("right_entity")): sel,
    })


def _simple_wing_schema(defaults: dict | None = None) -> vol.Schema:
    """Single-wing simple: one contact sensor, no wing label."""
    d = defaults or {}
    return vol.Schema({
        vol.Required("primary_entity", default=d.get("primary_entity")): selector(
            {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
        ),
    })


def _simple_wings_schema(num_wings: int, defaults: dict | None = None) -> vol.Schema:
    """Multi-wing simple: one contact sensor per wing, all on one page."""
    d = defaults or {}
    return vol.Schema({
        vol.Required(f"{name}_entity", default=d.get(f"{name}_entity")): selector(
            {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
        )
        for name in WING_NAMES.get(num_wings, [])
    })


def _tilt_wing_schema(window_type: str, defaults: dict | None = None) -> vol.Schema:
    """Single-wing tilt: sensor type + entities, no wing label."""
    d = defaults or {}
    default_type = SENSOR_TYPES_FOR[window_type][0]
    schema = vol.Schema({
        vol.Required("sensor_type", default=d.get("sensor_type", default_type)): selector({
            "select": {
                "options": [{"label": st, "value": st} for st in SENSOR_TYPES_FOR[window_type]],
                "translation_key": "sensor_type",
            }
        }),
        vol.Required("primary_entity", default=d.get("primary_entity")): selector(
            {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
        ),
    })
    if any(st in _NEEDS_SECONDARY for st in SENSOR_TYPES_FOR[window_type]):
        schema = schema.extend({
            vol.Optional("secondary_entity", default=d.get("secondary_entity")): selector({"entity": {}}),
        })
    return schema


def _tilt_wings_schema(window_type: str, num_wings: int, defaults: dict | None = None) -> vol.Schema:
    """Multi-wing tilt: sensor type + entities per wing, all on one page."""
    d = defaults or {}
    default_type = SENSOR_TYPES_FOR[window_type][0]
    needs_secondary = any(st in _NEEDS_SECONDARY for st in SENSOR_TYPES_FOR[window_type])
    fields: dict = {}
    for name in WING_NAMES.get(num_wings, []):
        fields[vol.Required(f"{name}_sensor_type", default=d.get(f"{name}_sensor_type", default_type))] = selector({
            "select": {
                "options": [{"label": st, "value": st} for st in SENSOR_TYPES_FOR[window_type]],
                "translation_key": "sensor_type",
            }
        })
        fields[vol.Required(f"{name}_primary", default=d.get(f"{name}_primary"))] = selector(
            {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
        )
        if needs_secondary:
            fields[vol.Optional(f"{name}_secondary", default=d.get(f"{name}_secondary"))] = selector(
                {"entity": {}}
            )
    return vol.Schema(fields)


def _init_temp(window_type: str, num_wings: int, existing_wings: list | None = None) -> dict[str, Any]:
    return {
        "window_type": window_type,
        "num_wings": num_wings,
        "wings": [],
        "existing_wings": existing_wings or [],
    }


def _entity_suggested_name(hass: Any, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    if state:
        fname = state.attributes.get("friendly_name", "")
        if fname:
            return fname
    return entity_id.split(".")[-1].replace("_", " ").title()


def _existing_simple_wings_defaults(existing_wings: list, num_wings: int) -> dict:
    defaults: dict = {}
    for i, name in enumerate(WING_NAMES.get(num_wings, [])):
        if i < len(existing_wings):
            defaults[f"{name}_entity"] = existing_wings[i].get("primary_entity")
    return defaults


def _existing_tilt_wings_defaults(existing_wings: list, num_wings: int, window_type: str) -> dict:
    defaults: dict = {}
    default_type = SENSOR_TYPES_FOR[window_type][0]
    for i, name in enumerate(WING_NAMES.get(num_wings, [])):
        if i < len(existing_wings):
            w = existing_wings[i]
            defaults[f"{name}_sensor_type"] = w.get("sensor_type", default_type)
            defaults[f"{name}_primary"] = w.get("primary_entity")
            defaults[f"{name}_secondary"] = w.get("secondary_entity")
    return defaults


# ---------------------------------------------------------------------------
# Config Flow
# ---------------------------------------------------------------------------

class ExtendedWindowStatusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Extended window status."""

    VERSION = 4

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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

    async def async_step_skylight(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._temp_data["wings"] = [{
                "sensor_type": SENSOR_TYPE_ROTARY,
                "primary_entity": user_input["primary_entity"],
                "secondary_entity": user_input["secondary_entity"],
                "angle_closed": int(user_input["angle_closed"]),
                "angle_open": int(user_input["angle_open"]),
            }]
            return await self.async_step_name()
        return self.async_show_form(step_id="skylight", data_schema=_skylight_schema(), errors=errors)

    async def async_step_sliding(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            left, right = user_input["left_entity"], user_input["right_entity"]
            self._temp_data["wings"] = [
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left,  "secondary_entity": None},
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
            ]
            return await self.async_step_name()
        return self.async_show_form(step_id="sliding", data_schema=_sliding_schema(), errors=errors)

    async def async_step_num_wings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
                    return await (self.async_step_simple_wing() if num_wings == 1 else self.async_step_simple_wings())
                return await (self.async_step_tilt_wing() if num_wings == 1 else self.async_step_tilt_wings())
        return self.async_show_form(
            step_id="num_wings",
            data_schema=_num_wings_schema(window_type),
            errors=errors,
            description_placeholders={"window_type": window_type},
        )

    async def async_step_simple_wing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Single-wing simple window."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._temp_data["wings"] = [{
                "sensor_type": SENSOR_TYPE_SIMPLE,
                "primary_entity": user_input["primary_entity"],
                "secondary_entity": None,
            }]
            return await self.async_step_name()
        return self.async_show_form(step_id="simple_wing", data_schema=_simple_wing_schema(), errors=errors)

    async def async_step_simple_wings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Multi-wing simple window: all wings on one page."""
        errors: dict[str, str] = {}
        num_wings: int = self._temp_data["num_wings"]
        if user_input is not None:
            self._temp_data["wings"] = [
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": user_input[f"{name}_entity"], "secondary_entity": None}
                for name in WING_NAMES.get(num_wings, [])
            ]
            return await self.async_step_name()
        return self.async_show_form(step_id="simple_wings", data_schema=_simple_wings_schema(num_wings), errors=errors)

    async def async_step_tilt_wing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Single-wing tilt window."""
        errors: dict[str, str] = {}
        window_type: str = self._temp_data["window_type"]
        if user_input is not None:
            st = user_input["sensor_type"]
            secondary = user_input.get("secondary_entity") or None
            if st in _NEEDS_SECONDARY and not secondary:
                errors["secondary_entity"] = "secondary_required"
            else:
                self._temp_data["wings"] = [{
                    "sensor_type": st,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": secondary,
                }]
                return await self.async_step_name()
        return self.async_show_form(step_id="tilt_wing", data_schema=_tilt_wing_schema(window_type), errors=errors)

    async def async_step_tilt_wings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Multi-wing tilt window: all wings on one page."""
        errors: dict[str, str] = {}
        num_wings: int = self._temp_data["num_wings"]
        window_type: str = self._temp_data["window_type"]
        if user_input is not None:
            wings = []
            for name in WING_NAMES.get(num_wings, []):
                st = user_input[f"{name}_sensor_type"]
                secondary = user_input.get(f"{name}_secondary") or None
                if st in _NEEDS_SECONDARY and not secondary:
                    errors[f"{name}_secondary"] = "secondary_required"
                else:
                    wings.append({"sensor_type": st, "primary_entity": user_input[f"{name}_primary"], "secondary_entity": secondary})
            if not errors:
                self._temp_data["wings"] = wings
                return await self.async_step_name()
            return self.async_show_form(step_id="tilt_wings", data_schema=_tilt_wings_schema(window_type, num_wings, user_input), errors=errors)
        return self.async_show_form(step_id="tilt_wings", data_schema=_tilt_wings_schema(window_type, num_wings), errors=errors)

    async def async_step_name(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                new_primaries = {w["primary_entity"] for w in self._temp_data["wings"]}
                for existing in self._async_current_entries():
                    existing_data = {**existing.data, **existing.options}
                    if new_primaries & {w["primary_entity"] for w in existing_data.get("wings", [])}:
                        return self.async_abort(reason="already_configured")
                return self.async_create_entry(
                    title=name,
                    data={CONF_NAME: name, "window_type": self._temp_data["window_type"], "wings": self._temp_data["wings"]},
                )
        suggested = _entity_suggested_name(self.hass, self._temp_data["wings"][0]["primary_entity"])
        return self.async_show_form(step_id="name", data_schema=_name_schema({CONF_NAME: suggested}), errors=errors)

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

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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

    async def async_step_skylight(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            self._temp_data["wings"] = [{
                "sensor_type": SENSOR_TYPE_ROTARY,
                "primary_entity": user_input["primary_entity"],
                "secondary_entity": user_input["secondary_entity"],
                "angle_closed": int(user_input["angle_closed"]),
                "angle_open": int(user_input["angle_open"]),
            }]
            return await self.async_step_name()
        defaults = {}
        if existing:
            defaults["primary_entity"]   = existing[0].get("primary_entity")
            defaults["secondary_entity"] = existing[0].get("secondary_entity")
            defaults["angle_closed"]     = existing[0].get("angle_closed", 0)
            defaults["angle_open"]       = existing[0].get("angle_open", 200)
        return self.async_show_form(step_id="skylight", data_schema=_skylight_schema(defaults), errors=errors)

    async def async_step_sliding(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            left, right = user_input["left_entity"], user_input["right_entity"]
            self._temp_data["wings"] = [
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left,  "secondary_entity": None},
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
            ]
            return await self.async_step_name()
        defaults = {}
        if len(existing) >= 2:
            defaults["left_entity"]  = existing[0]["primary_entity"]
            defaults["right_entity"] = existing[1]["primary_entity"]
        return self.async_show_form(step_id="sliding", data_schema=_sliding_schema(defaults), errors=errors)

    async def async_step_num_wings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
                    return await (self.async_step_simple_wing() if num_wings == 1 else self.async_step_simple_wings())
                return await (self.async_step_tilt_wing() if num_wings == 1 else self.async_step_tilt_wings())
        defaults = {"num_wings": str(len(existing_wings) or WINGS_MIN[window_type])}
        return self.async_show_form(
            step_id="num_wings",
            data_schema=_num_wings_schema(window_type, defaults),
            errors=errors,
            description_placeholders={"window_type": window_type},
        )

    async def async_step_simple_wing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            self._temp_data["wings"] = [{
                "sensor_type": SENSOR_TYPE_SIMPLE,
                "primary_entity": user_input["primary_entity"],
                "secondary_entity": None,
            }]
            return await self.async_step_name()
        defaults = {"primary_entity": existing[0]["primary_entity"]} if existing else {}
        return self.async_show_form(step_id="simple_wing", data_schema=_simple_wing_schema(defaults), errors=errors)

    async def async_step_simple_wings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        num_wings: int = self._temp_data["num_wings"]
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            self._temp_data["wings"] = [
                {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": user_input[f"{name}_entity"], "secondary_entity": None}
                for name in WING_NAMES.get(num_wings, [])
            ]
            return await self.async_step_name()
        defaults = _existing_simple_wings_defaults(existing, num_wings)
        return self.async_show_form(step_id="simple_wings", data_schema=_simple_wings_schema(num_wings, defaults), errors=errors)

    async def async_step_tilt_wing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        window_type: str = self._temp_data["window_type"]
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            st = user_input["sensor_type"]
            secondary = user_input.get("secondary_entity") or None
            if st in _NEEDS_SECONDARY and not secondary:
                errors["secondary_entity"] = "secondary_required"
            else:
                self._temp_data["wings"] = [{
                    "sensor_type": st,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": secondary,
                }]
                return await self.async_step_name()
        defaults = existing[0] if existing else {}
        return self.async_show_form(step_id="tilt_wing", data_schema=_tilt_wing_schema(window_type, defaults), errors=errors)

    async def async_step_tilt_wings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        num_wings: int = self._temp_data["num_wings"]
        window_type: str = self._temp_data["window_type"]
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            wings = []
            for name in WING_NAMES.get(num_wings, []):
                st = user_input[f"{name}_sensor_type"]
                secondary = user_input.get(f"{name}_secondary") or None
                if st in _NEEDS_SECONDARY and not secondary:
                    errors[f"{name}_secondary"] = "secondary_required"
                else:
                    wings.append({"sensor_type": st, "primary_entity": user_input[f"{name}_primary"], "secondary_entity": secondary})
            if not errors:
                self._temp_data["wings"] = wings
                return await self.async_step_name()
            return self.async_show_form(step_id="tilt_wings", data_schema=_tilt_wings_schema(window_type, num_wings, user_input), errors=errors)
        defaults = _existing_tilt_wings_defaults(existing, num_wings, window_type)
        return self.async_show_form(step_id="tilt_wings", data_schema=_tilt_wings_schema(window_type, num_wings, defaults), errors=errors)

    async def async_step_name(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                return self.async_create_entry(
                    title=name,
                    data={CONF_NAME: name, "window_type": self._temp_data["window_type"], "wings": self._temp_data["wings"]},
                )
        name_default = self._temp_data.get("existing_name", "")
        if not name_default:
            wings = self._temp_data.get("wings", [])
            if wings:
                name_default = _entity_suggested_name(self.hass, wings[0]["primary_entity"])
        return self.async_show_form(step_id="name", data_schema=_name_schema({CONF_NAME: name_default}), errors=errors)
