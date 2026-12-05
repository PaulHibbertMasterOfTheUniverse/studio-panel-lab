"""Settings for the YAML-configured Studio Panel Lab bridge."""

from homeassistant import config_entries

from . import DOMAIN


class StudioPanelLabConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one settings entry for an existing bridge."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if "echo_bindings" not in self.hass.data.get(DOMAIN, {}):
            return self.async_abort(reason="yaml_required")
        return self.async_abort(reason="use_yaml")
