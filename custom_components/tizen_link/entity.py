"""Base entity for Tizen Link."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import TizenCommandError, TizenError, TvInput
from .const import DOMAIN, INPUT_TV
from .coordinator import TizenLinkCoordinator

# The TV needs a moment before it reports the new input.
SWITCH_DELAY = 1.5


class TizenLinkEntity(CoordinatorEntity[TizenLinkCoordinator]):
    """Entity of one TV."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TizenLinkCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        device_id = entry.unique_id or entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer="Samsung",
            name=entry.title,
        )

    @property
    def _active_input(self) -> TvInput | None:
        return next((i for i in self.coordinator.data.inputs or () if i.active), None)

    @property
    def _input(self) -> str | None:
        """Return the port on screen, None while the TV is off or it is not known."""
        data = self.coordinator.data
        if not data.power_on or data.inputs is None:
            return None
        return self._active_input.port if self._active_input else INPUT_TV

    async def _async_run(self, command: Coroutine[Any, Any, None]) -> None:
        """Run a command and translate its error."""
        try:
            await command
        except TizenError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _async_switch(
        self, command: Coroutine[Any, Any, None], delay: float | None = None
    ) -> None:
        """Run a command that needs the TV on and read the new state."""
        if not self.coordinator.data.power_on:
            command.close()
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="tv_off"
            )
        await self._async_run(command)
        await asyncio.sleep(SWITCH_DELAY if delay is None else delay)
        await self.coordinator.async_request_refresh()

    async def _async_to_tv(self) -> None:
        # KEY_TV would open the tuner, which is useless without an antenna.
        await self.coordinator.client.async_send_key("KEY_HOME")

    async def _async_to_hdmi(self) -> None:
        client = self.coordinator.client
        if source_id := self.coordinator.hdmi_source_id:
            try:
                await client.async_select_input(source_id)
            except TizenCommandError:
                pass  # The TV does not support the direct command.
            else:
                return
        await client.async_send_key("KEY_HDMI")
