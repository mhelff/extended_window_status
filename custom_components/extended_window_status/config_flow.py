import logging
from typing import Any

import probatio
import voluptuous as vol
from homeassistant import data_entry_flow
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import selector

from .const import (
    DOMAIN,
    SENSOR_TYPE_DOUBLE,
    SENSOR_TYPE_ROTARY,
    SENSOR_TYPE_SIMPLE,
    WINDOW_TYPE_SIMPLE,
    WINDOW_TYPE_SKYLIGHT,
    WINDOW_TYPE_SLIDING,
    WINDOW_TYPE_TILT,
    WING_NAMES,
    WINGS_MAX,
    WINGS_MIN,
)

_LOGGER = logging.getLogger(__name__)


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


# Tilt window: one page with the number of wings and one section per wing. Sections and
# the tilt-detection sensor are shown/hidden live via `visible` conditions (HA 2026.12+).
TILT_DETECTION_ROTARY = SENSOR_TYPE_ROTARY
TILT_DETECTION_SECOND_CONTACT = SENSOR_TYPE_DOUBLE
TILT_DETECTION_NONE = "none"
TILT_DETECTIONS = [TILT_DETECTION_ROTARY, TILT_DETECTION_SECOND_CONTACT, TILT_DETECTION_NONE]

# Section key → wing counts in which the section is shown (left/right are shared by 2 and 3)
_TILT_SECTIONS: dict[str, list[str]] = {
    "w1": ["1"],
    "left": ["2", "3"],
    "center": ["3"],
    "right": ["2", "3"],
}


def _horizontal_select(options: list[str], translation_key: str | None = None) -> Any:
    """Single-choice select shown as options side by side (frontend `box` mode = ha-select-box).

    The backend schema of SelectSelector only knows `list` (vertical radios) and `dropdown`,
    so the frontend-only `box` mode is set after validation; it is passed through unchanged
    when the form is serialized and does not affect input validation.
    """
    config: dict[str, Any] = {"options": options}
    if translation_key:
        config["translation_key"] = translation_key
    sel = selector({"select": config})
    sel.config = {**sel.config, "mode": "box", "box_max_columns": len(options)}
    return sel


def _tilt_wing_section(defaults: dict) -> section:
    """Per-wing section: contact sensor, kind of tilt detection, matching tilt sensor."""
    contact = {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
    return section(probatio.Schema({
        probatio.Required(
            "primary_entity", description={"suggested_value": defaults.get("primary_entity")}
        ): selector(contact),
        probatio.Required(
            "tilt_detection", default=defaults.get("tilt_detection", TILT_DETECTION_ROTARY)
        ): _horizontal_select(TILT_DETECTIONS, "tilt_detection"),
        data_entry_flow.Required(
            "rotation_entity",
            description={"suggested_value": defaults.get("rotation_entity")},
            visible={"field": "tilt_detection", "value": TILT_DETECTION_ROTARY},
        ): selector({"entity": {}}),
        data_entry_flow.Required(
            "tilt_entity",
            description={"suggested_value": defaults.get("tilt_entity")},
            visible={"field": "tilt_detection", "value": TILT_DETECTION_SECOND_CONTACT},
        ): selector(contact),
    }), {"collapsed": False})


def _tilt_schema(num_wings: int, existing_wings: list | None = None) -> probatio.Schema:
    """Number of wings + one section per wing; only the sections for the chosen count are shown."""
    fields: dict = {
        probatio.Required("num_wings", default=str(num_wings)): _horizontal_select(["1", "2", "3"]),
    }
    for key, counts in _TILT_SECTIONS.items():
        fields[data_entry_flow.Optional(
            key, visible={"field": "num_wings", "operator": "in", "value": counts}
        )] = _tilt_wing_section(_tilt_section_defaults(key, existing_wings or []))
    return probatio.Schema(fields)


def _tilt_section_defaults(key: str, existing_wings: list) -> dict:
    """Pre-fill a section from the stored wings: w1/left = wing 1, center = 2 of 3, right = last."""
    n = len(existing_wings)
    index = {"w1": 0, "left": 0, "center": 1 if n == 3 else None, "right": n - 1 if n >= 2 else None}[key]
    if index is None or index >= n:
        return {}
    w = existing_wings[index]
    st = w.get("sensor_type")
    detection = st if st in (SENSOR_TYPE_ROTARY, SENSOR_TYPE_DOUBLE) else TILT_DETECTION_NONE
    return {
        "primary_entity": w.get("primary_entity"),
        "tilt_detection": detection,
        "rotation_entity": w.get("secondary_entity") if detection == TILT_DETECTION_ROTARY else None,
        "tilt_entity": w.get("secondary_entity") if detection == TILT_DETECTION_SECOND_CONTACT else None,
    }


def _tilt_wings_from_input(user_input: dict) -> list[dict]:
    """Convert the visible wing sections into the stored wing list (order: left, center, right)."""
    num_wings = int(user_input["num_wings"])
    wings = []
    for key in WING_NAMES[num_wings]:
        sec = user_input[key]
        detection = sec["tilt_detection"]
        if detection == TILT_DETECTION_ROTARY:
            wings.append({"sensor_type": SENSOR_TYPE_ROTARY, "primary_entity": sec["primary_entity"],
                          "secondary_entity": sec["rotation_entity"]})
        elif detection == TILT_DETECTION_SECOND_CONTACT:
            wings.append({"sensor_type": SENSOR_TYPE_DOUBLE, "primary_entity": sec["primary_entity"],
                          "secondary_entity": sec["tilt_entity"]})
        else:
            wings.append({"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": sec["primary_entity"],
                          "secondary_entity": None})
    return wings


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
            if window_type == WINDOW_TYPE_TILT:
                return await self.async_step_tilt()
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
                return await (self.async_step_simple_wing() if num_wings == 1 else self.async_step_simple_wings())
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

    async def async_step_tilt(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tilt window: number of wings and the sensors of every wing on one page."""
        if user_input is not None:
            self._temp_data["wings"] = _tilt_wings_from_input(user_input)
            self._temp_data["num_wings"] = len(self._temp_data["wings"])
            return await self.async_step_name()
        return self.async_show_form(step_id="tilt", data_schema=_tilt_schema(1))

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
            if window_type == WINDOW_TYPE_TILT:
                return await self.async_step_tilt()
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
                return await (self.async_step_simple_wing() if num_wings == 1 else self.async_step_simple_wings())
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

    async def async_step_tilt(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tilt window: number of wings and the sensors of every wing on one page."""
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            self._temp_data["wings"] = _tilt_wings_from_input(user_input)
            self._temp_data["num_wings"] = len(self._temp_data["wings"])
            return await self.async_step_name()
        num_wings = len(existing) if 1 <= len(existing) <= 3 else 1
        return self.async_show_form(step_id="tilt", data_schema=_tilt_schema(num_wings, existing))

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
