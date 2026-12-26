"""Coordinator for Tizen Link."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    TizenAuthError,
    TizenClient,
    TizenConnectionError,
    TizenError,
    TvInfo,
    TvInput,
    TvVolume,
    send_magic_packet,
)
from .const import (
    CLIENT_NAME,
    CONF_APPS,
    CONF_VOLUME_ENTITY,
    DOMAIN,
    INPUT_TV,
    KNOWN_APPS,
    OTHER_APPS,
    SCAN_INTERVAL,
    TIZENBREW,
    parse_app,
)

_LOGGER = logging.getLogger(__name__)

# One lost reply must not look like the TV was turned off.
OFF_AFTER_FAILURES = 2
# The last known input is kept this many times before it becomes unknown.
KEEP_INPUTS = 2
# A TV that does not offer its volume is asked again after this many updates.
VOLUME_RETRY = 12

POWER_TIMEOUT = 12.0
POWER_POLL = 1.0

type TizenLinkConfigEntry = ConfigEntry[TizenLinkCoordinator]


@dataclass(frozen=True, slots=True)
class OpenApp:
    """The app opened last."""

    app_id: str
    name: str


@dataclass(frozen=True, slots=True)
class TizenLinkData:
    """State of the TV; inputs are None when they could not be read."""

    power_on: bool
    inputs: tuple[TvInput, ...] | None = ()
    volume: TvVolume | None = None
    app: OpenApp | None = None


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
        self._info_failures = 0
        self._input_failures = 0
        self._apps_checked = False
        # Names of the installed apps by identifier.
        self._installed: dict[str, str] = {}
        self._visible_app: str | None = None
        self._tizenbrew_running: bool | None = None
        self._tizenbrew_open = False
        self._volume_skip = 0
        self._power_lock = asyncio.Lock()

    @property
    def hdmi_source_id(self) -> str | None:
        """Return the HDMI input to switch to: the only one, or the last one used."""
        known = [
            i.source_id for i in self.data.inputs or () if i.port.startswith("HDMI")
        ]
        if len(known) == 1:
            return known[0]
        return self._last_hdmi if self._last_hdmi in known else None

    @property
    def apps(self) -> dict[str, str]:
        """Return identifiers of apps by name: the chosen ones, or those found."""
        entry = self.config_entry
        values = entry.options.get(CONF_APPS)
        if values is None:
            values = entry.data.get(CONF_APPS, [])
        return dict(app for value in values if (app := parse_app(value)))

    async def _async_find_apps(self) -> None:
        """Look for known apps once after the start."""
        if self._apps_checked:
            return
        try:
            # The names chosen in the options win.
            names = KNOWN_APPS | OTHER_APPS | {i: name for name, i in self.apps.items()}
            installed = {
                app_id: name
                for app_id, name in names.items()
                if await self.client.async_has_app(app_id)
            }
        except TizenError as err:
            _LOGGER.debug("Apps were not read: %s", err)
            return
        self._apps_checked = True
        self._installed = installed
        self._save(CONF_APPS, [i for i in KNOWN_APPS if i in installed])

    @callback
    def app_launched(self, app_id: str) -> None:
        """Remember that TizenBrew was opened, it may have been in the background."""
        if app_id == TIZENBREW:
            self._tizenbrew_running = False

    async def _async_find_visible(self) -> str | None:
        # Only one app is visible; the previous one is the most likely.
        for app_id in sorted(self._installed, key=lambda i: i != self._visible_app):
            if app_id != TIZENBREW:
                app = await self.client.async_get_app(app_id)
                if app and app.visible:
                    return app_id
        return None

    async def _async_read_app(self, inputs: tuple[TvInput, ...]) -> OpenApp | None:
        """Return the app opened last, while the TV shows its own content.

        TizenBrew is never reported as visible. It is considered open since it
        started until another app is opened.
        """
        if any(item.active and item.port != INPUT_TV for item in inputs):
            self._visible_app = None
            self._tizenbrew_open = False
            return None
        try:
            visible = await self._async_find_visible()
            tizenbrew = (
                await self.client.async_get_app(TIZENBREW)
                if TIZENBREW in self._installed
                else None
            )
        except TizenError as err:
            _LOGGER.debug("The open app was not read: %s", err)
            return self.data.app if self.data else None
        running = tizenbrew is not None and tizenbrew.running
        if not running:
            self._tizenbrew_open = False
        elif self._tizenbrew_running is False:
            self._tizenbrew_open = True
        elif visible and visible != self._visible_app:
            self._tizenbrew_open = False
        self._tizenbrew_running = running
        self._visible_app = visible
        app_id = visible or (TIZENBREW if self._tizenbrew_open else None)
        return OpenApp(app_id, self._installed[app_id]) if app_id else None

    async def _async_read_volume(self) -> TvVolume | None:
        if self.config_entry.options.get(CONF_VOLUME_ENTITY):
            return None
        if self._volume_skip:
            self._volume_skip -= 1
            return None
        try:
            return await self.client.async_get_volume()
        except TizenError as err:
            _LOGGER.debug("The volume was not read: %s", err)
            self._volume_skip = VOLUME_RETRY
            return None

    @callback
    def _save_token(self, token: str) -> None:
        self._save(CONF_TOKEN, token)

    @callback
    def _save(self, key: str, value: str | list[str]) -> None:
        if self.config_entry.data.get(key) != value:
            self.hass.config_entries.async_update_entry(
                self.config_entry, data={**self.config_entry.data, key: value}
            )

    async def _async_is_on(self) -> bool:
        """Read the power state; a TV in deep sleep does not answer."""
        try:
            return (await self.client.async_get_info()).power_on
        except TizenConnectionError:
            return False

    async def _async_wait_for_power(self, power_on: bool) -> bool:
        deadline = time.monotonic() + POWER_TIMEOUT
        while time.monotonic() < deadline:
            await asyncio.sleep(POWER_POLL)
            if await self._async_is_on() is power_on:
                return True
        return False

    async def async_set_power(self, power_on: bool) -> None:
        """Turn the TV on or off.

        KEY_POWER is a toggle, so it is sent at most once and only when the TV
        reports the opposite state.
        """
        async with self._power_lock:
            if await self._async_is_on() is not power_on:
                await self._async_toggle_power(power_on)
        await self.async_request_refresh()

    async def _async_toggle_power(self, power_on: bool) -> None:
        mac = self.config_entry.data.get(CONF_MAC)
        try:
            await self.client.async_send_key("KEY_POWER")
        except TizenConnectionError:
            # In deep sleep only Wake-on-LAN can help.
            if not power_on or not mac:
                raise
        else:
            if await self._async_wait_for_power(power_on):
                return
        if power_on and mac:
            try:
                await self.hass.async_add_executor_job(send_magic_packet, mac)
            except OSError as err:
                raise TizenConnectionError(f"Wake-on-LAN failed: {err}") from err
            if await self._async_wait_for_power(True):
                return
        raise TizenConnectionError("The TV did not change its power state")

    async def _async_update_data(self) -> TizenLinkData:
        info: TvInfo | None = None
        try:
            info = await self.client.async_get_info()
        except TizenConnectionError:
            self._info_failures += 1
            if (
                self.data
                and self.data.power_on
                and self._info_failures < OFF_AFTER_FAILURES
            ):
                return self.data
        except TizenError as err:
            raise UpdateFailed(str(err)) from err
        else:
            self._info_failures = 0
            if info.mac:
                self._save(CONF_MAC, info.mac)

        if info is None or not info.power_on:
            self._input_failures = 0
            self._visible_app = None
            # An app found running after the TV is turned on was just opened.
            self._tizenbrew_running = self._tizenbrew_open = False
            await self.client.async_close()
            return TizenLinkData(power_on=False)

        try:
            inputs = await self.client.async_get_inputs()
        except TizenAuthError as err:
            # Stops polling, so the TV does not show the prompt again and again.
            raise ConfigEntryAuthFailed(str(err)) from err
        except TizenError as err:
            # The power state is known, so the entities stay available. This is
            # common while the TV is starting or turning off.
            self._input_failures += 1
            _LOGGER.debug("Inputs were not read: %s", err)
            keep = self.data and self.data.power_on
            if keep and self._input_failures <= KEEP_INPUTS:
                return self.data
            return TizenLinkData(power_on=True, inputs=None)

        await self._async_find_apps()

        self._input_failures = 0
        for item in inputs:
            if item.active and item.port.startswith("HDMI"):
                self._last_hdmi = item.source_id
        return TizenLinkData(
            power_on=True,
            inputs=inputs,
            volume=await self._async_read_volume(),
            app=await self._async_read_app(inputs),
        )
