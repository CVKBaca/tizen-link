"""Config flow for Tizen Link."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import (
    TizenAuthError,
    TizenClient,
    TizenCommandError,
    TizenConnectionError,
    TvInfo,
)
from .const import CLIENT_NAME, DOMAIN

_LOGGER = logging.getLogger(__name__)


class TizenLinkConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def _async_pair(
        self, host: str
    ) -> tuple[TvInfo | None, str | None, dict[str, str]]:
        """Pair with the TV; returns its info, the token and form errors."""
        client = TizenClient(
            async_get_clientsession(self.hass), host, client_name=CLIENT_NAME
        )
        try:
            info = await client.async_get_info()
            if not info.power_on:
                return None, None, {"base": "tv_off"}
            await client.async_get_inputs()
        except TizenConnectionError:
            return None, None, {"base": "cannot_connect"}
        except TizenAuthError:
            return None, None, {"base": "not_confirmed"}
        except TizenCommandError as err:
            _LOGGER.warning("TV is not supported: %s", err)
            return None, None, {"base": "not_supported"}
        finally:
            await client.async_close()
        return info, client.token, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address and pair."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            info, token, errors = await self._async_pair(host)
            if info is not None:
                await self.async_set_unique_id(info.device_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                return self.async_create_entry(
                    title=info.name, data={CONF_HOST: host, CONF_TOKEN: token}
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_HOST): str}), user_input
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start pairing again after the TV refused access."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair again."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            info, token, errors = await self._async_pair(entry.data[CONF_HOST])
            if info is not None:
                await self.async_set_unique_id(info.device_id)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: token}
                )
        return self.async_show_form(step_id="reauth_confirm", errors=errors)
