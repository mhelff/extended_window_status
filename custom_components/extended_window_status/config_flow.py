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

from .const import DOMAIN, MODE_BINARY_TILT, MODE_ROTARY_TILT

_LOGGER = logging.getLogger(__name__)


class ExtendedWindowStatusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Extended window status."""

    VERSION = 3

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step: enter name and select base entity."""
        _LOGGER.debug("Config flow step: user, input: %s", user_input)
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                self._temp_data: dict[str, Any] = {
                    CONF_NAME: name,
                    "base_entity": user_input["base_entity"],
                }
                _LOGGER.debug("User step done, name=%s", name)
                return await self.async_step_mode()

        return self.async_show_form(
            step_id="user",
            data_schema=self._get_user_schema(),
            errors=errors,
        )

    def _get_user_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_NAME): selector({"text": {}}),
                vol.Required("base_entity"): selector(
                    {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
                ),
            }
        )

    async def async_step_mode(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the mode selection step."""
        _LOGGER.debug("Config flow step: mode, input: %s", user_input)
        if user_input is not None:
            self._temp_data["mode"] = user_input["mode"]
            return await self.async_step_second_entity()

        return self.async_show_form(
            step_id="mode",
            data_schema=vol.Schema(
                {
                    vol.Required("mode"): selector(
                        {
                            "select": {
                                "options": [
                                    {"label": "Rotary value", "value": MODE_ROTARY_TILT},
                                    {"label": "Another window sensor", "value": MODE_BINARY_TILT},
                                ],
                                "translation_key": "mode",
                            }
                        }
                    ),
                }
            ),
            errors={},
        )

    async def async_step_second_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the second entity selection step based on mode."""
        _LOGGER.debug("Config flow step: second_entity, input: %s", user_input)
        if user_input is not None:
            self._temp_data["second_entity"] = user_input["second_entity"]
            return self.async_create_entry(
                title=self._temp_data[CONF_NAME],
                data=self._temp_data,
            )

        mode = self._temp_data["mode"]
        schema = vol.Schema(
            {
                vol.Required("second_entity"): selector(
                    {"entity": {}}
                    if mode == MODE_ROTARY_TILT
                    else {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
                )
            }
        )
        return self.async_show_form(step_id="second_entity", data_schema=schema, errors={})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return ExtendedWindowStatusOptionsFlow(config_entry)


class ExtendedWindowStatusOptionsFlow(OptionsFlow):
    """Handle options flow for Extended window status."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize options flow."""
        super().__init__()
        _LOGGER.debug("Initialized options flow for %s", config_entry.entry_id)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step of options flow."""
        errors: dict[str, str] = {}
        current: dict[str, Any] = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "name_empty"
            else:
                self._temp_data = {
                    CONF_NAME: name,
                    "base_entity": user_input["base_entity"],
                    "mode": user_input["mode"],
                }
                return await self.async_step_second_entity()

        return self.async_show_form(
            step_id="init",
            data_schema=self._get_init_schema(current),
            errors=errors,
        )

    async def async_step_second_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the second entity selection step in options flow."""
        _LOGGER.debug("Options flow step: second_entity, input: %s", user_input)
        current: dict[str, Any] = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            self._temp_data["second_entity"] = user_input["second_entity"]
            return self.async_create_entry(title="", data=self._temp_data)

        mode = self._temp_data["mode"]
        schema = vol.Schema(
            {
                vol.Required(
                    "second_entity", default=current.get("second_entity")
                ): selector(
                    {"entity": {}}
                    if mode == MODE_ROTARY_TILT
                    else {"entity": {"domain": ["binary_sensor", "input_boolean"]}}
                )
            }
        )
        return self.async_show_form(step_id="second_entity", data_schema=schema, errors={})

    def _get_init_schema(self, current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(
                    CONF_NAME, default=current.get(CONF_NAME, "")
                ): selector({"text": {}}),
                vol.Required(
                    "base_entity", default=current.get("base_entity")
                ): selector({"entity": {"domain": ["binary_sensor", "input_boolean"]}}),
                vol.Required(
                    "mode", default=current.get("mode", MODE_ROTARY_TILT)
                ): selector(
                    {
                        "select": {
                            "options": [
                                {"label": "Rotary value", "value": MODE_ROTARY_TILT},
                                {"label": "Another window sensor", "value": MODE_BINARY_TILT},
                            ],
                            "translation_key": "mode",
                        }
                    }
                ),
            }
        )
