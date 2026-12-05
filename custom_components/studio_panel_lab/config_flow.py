"""Settings for the YAML-configured Studio Panel Lab bridge."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from . import DOMAIN


class StudioPanelLabConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one settings entry for an existing bridge."""

    VERSION = 1

    async def async_step_import(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title="Studio Panel Lab", data={})

    async def async_step_user(self, user_input=None):
        if "echo_bindings" not in self.hass.data.get(DOMAIN, {}):
            return self.async_abort(reason="yaml_required")
        return await self.async_step_import()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return StudioPanelLabOptionsFlow()


class StudioPanelLabOptionsFlow(config_entries.OptionsFlow):
    """Store the voice acknowledgement preference."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(
                    "voice_device_chime",
                    default=self.config_entry.options.get("voice_device_chime", True),
                ): bool,
            }),
        )
