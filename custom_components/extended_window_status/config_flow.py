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
)

_LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------

def _type_schema(defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema({
        vol.Required("window_type", default=d.get("window_type", WINDOW_TYPE_TILT)): selector({
            "select": {
                "options": [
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


def _skylight_schema(defaults: dict | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema({
        vol.Required("primary_entity", default=d.get("primary_entity")): selector(
            {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
        ),
        vol.Required("secondary_entity", default=d.get("secondary_entity")): selector({"entity": {}}),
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


# Tilt / multi-wing window: one page with the number of wings and one section per wing;
# sections and sensor fields are shown/hidden live (HA 2026.12+).
TILT_DETECTION_ROTARY = SENSOR_TYPE_ROTARY
TILT_DETECTION_SECOND_CONTACT = SENSOR_TYPE_DOUBLE
TILT_DETECTION_NONE = "none"


# Wing sections are keyed by position; left/right are shared by 2 and 3 wings.
_TILT_SECTIONS: dict[str, list[int]] = {
    "w1": [1],
    "left": [2, 3],
    "center": [3],
    "right": [2, 3],
}
_CONTACT_DOMAINS = ["binary_sensor", "input_boolean"]


def _tilt_wing_section(defaults: dict) -> section:
    """Per-wing section: opening sensor, then the tilt detection as a choose selector.

    The choose selector shows one toggle per kind of tilt detection and, below it, the
    matching sensor picker (rotation sensor / second opening sensor) or nothing for "none".
    After validation HA only returns the value of the active choice, so the kind is
    derived from it: "none" → no tilt detection, a contact entity → second opening sensor,
    any other entity → rotation sensor.

    Pre-fill: the frontend (2026.12) always assigns a choose field's suggested value to the
    FIRST choice and wraps it as {active_choice: first, first: value}. So the suggested value
    is the plain stored value, and the stored kind of tilt detection is listed first.
    """
    choices = {
        TILT_DETECTION_ROTARY: {"selector": {"entity": {}}},
        TILT_DETECTION_SECOND_CONTACT: {"selector": {"entity": {"domain": _CONTACT_DOMAINS}}},
        TILT_DETECTION_NONE: {"selector": {"constant": {"value": TILT_DETECTION_NONE, "label": ""}}},
    }
    kind = defaults.get("tilt_kind")
    if kind in choices:
        choices = {kind: choices[kind], **{k: v for k, v in choices.items() if k != kind}}
    return section(probatio.Schema({
        probatio.Required(
            "primary_entity", description={"suggested_value": defaults.get("primary_entity")}
        ): selector({"entity": {"domain": _CONTACT_DOMAINS}}),
        probatio.Required(
            "tilt", description={"suggested_value": defaults.get("tilt")}
        ): selector({"choose": {"choices": choices, "translation_key": "tilt_detection"}}),
    }), {"collapsed": False})


def _tilt_schema(num_wings: int, existing_wings: list | None = None) -> probatio.Schema:
    """Number of wings (slider) + one section per wing; only the chosen count is shown."""
    fields: dict = {
        probatio.Required("num_wings", default=num_wings): selector({
            "number": {"min": 1, "max": 3, "step": 1, "mode": "slider"}
        }),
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
    if st in (SENSOR_TYPE_ROTARY, SENSOR_TYPE_DOUBLE) and w.get("secondary_entity"):
        kind, value = st, w["secondary_entity"]
    else:
        kind, value = TILT_DETECTION_NONE, TILT_DETECTION_NONE
    return {"primary_entity": w.get("primary_entity"), "tilt_kind": kind, "tilt": value}


def _tilt_wing_from_section(sec: dict) -> dict:
    """Convert one validated wing section into a stored wing."""
    tilt = sec["tilt"]
    if isinstance(tilt, dict):  # unvalidated input (defensive)
        tilt = tilt.get(tilt.get("active_choice"), TILT_DETECTION_NONE)
    if not tilt or tilt == TILT_DETECTION_NONE:
        return {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": sec["primary_entity"], "secondary_entity": None}
    sensor_type = SENSOR_TYPE_DOUBLE if tilt.split(".", 1)[0] in _CONTACT_DOMAINS else SENSOR_TYPE_ROTARY
    return {"sensor_type": sensor_type, "primary_entity": sec["primary_entity"], "secondary_entity": tilt}


def _tilt_wings_from_input(user_input: dict) -> list[dict]:
    """Convert the visible wing sections into the stored wing list (order: left, center, right)."""
    return [_tilt_wing_from_section(user_input[key]) for key in WING_NAMES[int(user_input["num_wings"])]]


def _init_temp(window_type: str, num_wings: int, existing_wings: list | None = None) -> dict[str, Any]:
    return {
        "window_type": window_type,
        "num_wings": num_wings,
        "wings": [],
        "existing_wings": existing_wings or [],
    }


def _check_sensors_in_use(
    hass: Any, fields: dict[str, str], exclude_entry_id: str | None = None
) -> tuple[dict[str, str], dict[str, str]]:
    """Errors for opening sensors that another entry already uses as opening sensor.

    ``fields`` maps the form field (or wing section) to the chosen opening sensor.
    Returns (errors, description_placeholders); the error is shown at that field and
    names the entry that uses the sensor.
    """
    in_use: dict[str, str] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id == exclude_entry_id:
            continue
        data = {**entry.data, **entry.options}
        for wing in data.get("wings", []):
            in_use.setdefault(wing["primary_entity"], entry.title)
    errors: dict[str, str] = {}
    titles: list[str] = []
    for field, entity_id in fields.items():
        if entity_id in in_use:
            errors[field] = "sensor_in_use"
            if in_use[entity_id] not in titles:
                titles.append(in_use[entity_id])
    return errors, {"entry": ", ".join(titles)}


def _tilt_primaries(user_input: dict) -> dict[str, str]:
    """Opening sensor per visible wing section."""
    return {
        key: user_input[key]["primary_entity"]
        for key in WING_NAMES[int(user_input["num_wings"])]
    }


def _entity_suggested_name(hass: Any, entity_id: str) -> str:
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
            return await self.async_step_tilt()
        # last_step=False → the frontend labels the button "Next" instead of "Submit"
        return self.async_show_form(step_id="user", data_schema=_type_schema(), last_step=False)

    async def async_step_skylight(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            errors, placeholders = _check_sensors_in_use(
                self.hass, {"primary_entity": user_input["primary_entity"]}
            )
            if not int(user_input["angle_open"]):
                errors["angle_open"] = "angle_open_zero"
            if not errors:
                self._temp_data["wings"] = [{
                    "sensor_type": SENSOR_TYPE_ROTARY,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": user_input["secondary_entity"],
                    "angle_open": int(user_input["angle_open"]),
                }]
                return await self.async_step_name()
        return self.async_show_form(
            step_id="skylight", data_schema=_skylight_schema(user_input),
            errors=errors, description_placeholders=placeholders,
        )

    async def async_step_sliding(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            left, right = user_input["left_entity"], user_input["right_entity"]
            errors, placeholders = _check_sensors_in_use(
                self.hass, {"left_entity": left, "right_entity": right}
            )
            if not errors:
                self._temp_data["wings"] = [
                    {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left,  "secondary_entity": None},
                    {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
                ]
                return await self.async_step_name()
        return self.async_show_form(
            step_id="sliding", data_schema=_sliding_schema(user_input),
            errors=errors, description_placeholders=placeholders,
        )

    async def async_step_tilt(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tilt window: number of wings and the sensors of every wing on one page."""
        if user_input is not None:
            wings = _tilt_wings_from_input(user_input)
            errors, placeholders = _check_sensors_in_use(self.hass, _tilt_primaries(user_input))
            if errors:
                return self.async_show_form(
                    step_id="tilt", data_schema=_tilt_schema(len(wings), wings),
                    errors=errors, description_placeholders=placeholders,
                )
            self._temp_data["wings"] = wings
            self._temp_data["num_wings"] = len(wings)
            return await self.async_step_name()
        return self.async_show_form(step_id="tilt", data_schema=_tilt_schema(1))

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
        """Reconfigure: the window type stays, so go straight to the detail page of the type."""
        current: dict[str, Any] = {**self.config_entry.data, **self.config_entry.options}
        window_type = current.get("window_type", WINDOW_TYPE_TILT)
        # "simple" can no longer be chosen; such entries are edited as tilt windows without tilt detection
        if window_type == WINDOW_TYPE_SIMPLE:
            window_type = WINDOW_TYPE_TILT
        self._temp_data: dict[str, Any] = _init_temp(window_type, 0, current.get("wings", []))
        self._temp_data["existing_name"] = current.get(CONF_NAME, "")
        if window_type == WINDOW_TYPE_SLIDING:
            self._temp_data["num_wings"] = 2
            return await self.async_step_sliding()
        if window_type == WINDOW_TYPE_SKYLIGHT:
            self._temp_data["num_wings"] = 1
            return await self.async_step_skylight()
        return await self.async_step_tilt()

    async def async_step_skylight(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            errors, placeholders = _check_sensors_in_use(
                self.hass, {"primary_entity": user_input["primary_entity"]}, self.config_entry.entry_id
            )
            if not int(user_input["angle_open"]):
                errors["angle_open"] = "angle_open_zero"
            if not errors:
                self._temp_data["wings"] = [{
                    "sensor_type": SENSOR_TYPE_ROTARY,
                    "primary_entity": user_input["primary_entity"],
                    "secondary_entity": user_input["secondary_entity"],
                    "angle_open": int(user_input["angle_open"]),
                }]
                return await self.async_step_name()
        defaults: dict[str, Any] = {}
        if user_input is not None:
            defaults = user_input
        elif existing:
            defaults["primary_entity"]   = existing[0].get("primary_entity")
            defaults["secondary_entity"] = existing[0].get("secondary_entity")
            defaults["angle_open"]       = existing[0].get("angle_open", 200)
        return self.async_show_form(
            step_id="skylight", data_schema=_skylight_schema(defaults),
            errors=errors, description_placeholders=placeholders,
        )

    async def async_step_sliding(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            left, right = user_input["left_entity"], user_input["right_entity"]
            errors, placeholders = _check_sensors_in_use(
                self.hass, {"left_entity": left, "right_entity": right}, self.config_entry.entry_id
            )
            if not errors:
                self._temp_data["wings"] = [
                    {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": left,  "secondary_entity": None},
                    {"sensor_type": SENSOR_TYPE_SIMPLE, "primary_entity": right, "secondary_entity": None},
                ]
                return await self.async_step_name()
        defaults: dict[str, Any] = {}
        if user_input is not None:
            defaults = user_input
        elif len(existing) >= 2:
            defaults["left_entity"]  = existing[0]["primary_entity"]
            defaults["right_entity"] = existing[1]["primary_entity"]
        return self.async_show_form(
            step_id="sliding", data_schema=_sliding_schema(defaults),
            errors=errors, description_placeholders=placeholders,
        )

    async def async_step_tilt(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tilt window: number of wings and the sensors of every wing on one page."""
        existing = self._temp_data.get("existing_wings", [])
        if user_input is not None:
            wings = _tilt_wings_from_input(user_input)
            errors, placeholders = _check_sensors_in_use(
                self.hass, _tilt_primaries(user_input), self.config_entry.entry_id
            )
            if errors:
                return self.async_show_form(
                    step_id="tilt", data_schema=_tilt_schema(len(wings), wings),
                    errors=errors, description_placeholders=placeholders,
                )
            self._temp_data["wings"] = wings
            self._temp_data["num_wings"] = len(wings)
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
