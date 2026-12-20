"""Coordinator for Tizen Link."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    TizenAuthError,
    TizenClient,
    TizenConnectionError,
    TizenError,
    TvInput,
)
from .const import CLIENT_NAME, DOMAIN, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

type TizenLinkConfigEntry = ConfigEntry[TizenLinkCoordinator]


@dataclass(frozen=True, slots=True)
class TizenLinkData:
    """State of the TV."""

    power_on: bool
    inputs: tuple[TvInput, ...] = ()


class TizenLinkCoordinator(DataUpdateCoordinator[TizenLinkData]):
    """Polls the TV; inputs are read only while the TV is on."""

    config_entry: TizenLinkConfigEntry

    def __init__(self, hass: HomeAssistant, entry: TizenLinkConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
            always_update=False,
        )
        self.client = TizenClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            client_name=CLIENT_NAME,
            token=entry.data.get(CONF_TOKEN),
            on_token=self._save_token,
        )
        self._last_hdmi: str | None = None

    @property
    def hdmi_source_id(self) -> str | None:
        """Return the HDMI input to switch to: the only one, or the last one used."""
        known = [i.source_id for i in self.data.inputs if i.port.startswith("HDMI")]
        if len(known) == 1:
            return known[0]
        return self._last_hdmi if self._last_hdmi in known else None

    @callback
    def _save_token(self, token: str) -> None:
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**self.config_entry.data, CONF_TOKEN: token}
        )

    async def _async_update_data(self) -> TizenLinkData:
        # A TV in standby either does not answer or reports that it is not on.
        try:
            power_on = (await self.client.async_get_info()).power_on
        except TizenConnectionError:
            power_on = False
        except TizenError as err:
            raise UpdateFailed(str(err)) from err

        if not power_on:
            await self.client.async_close()
            return TizenLinkData(power_on=False)

        try:
            inputs = await self.client.async_get_inputs()
        except TizenAuthError as err:
            # Stops polling, so the TV does not show the prompt again and again.
            raise ConfigEntryAuthFailed(str(err)) from err
        except TizenError as err:
            raise UpdateFailed(str(err)) from err
        for item in inputs:
            if item.active and item.port.startswith("HDMI"):
                self._last_hdmi = item.source_id
        return TizenLinkData(power_on=True, inputs=inputs)
