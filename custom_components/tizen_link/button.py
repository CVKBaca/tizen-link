"""Buttons of Tizen Link that switch between TV and HDMI."""

from __future__ import annotations

from abc import abstractmethod
import asyncio

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import TizenCommandError, TizenError
from .const import DOMAIN
from .coordinator import TizenLinkConfigEntry
from .entity import TizenLinkEntity

PARALLEL_UPDATES = 1

# The TV needs a moment before it reports the new input.
SWITCH_DELAY = 1.5


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TizenLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            SwitchToTvButton(coordinator, "switch_to_tv"),
            SwitchToHdmiButton(coordinator, "switch_to_hdmi"),
        ]
    )


class SwitchButton(TizenLinkEntity, ButtonEntity):
    """Switches what the TV shows."""

    @abstractmethod
    async def _async_switch(self) -> None:
        """Send the command."""

    async def async_press(self) -> None:
        """Switch and read the new state."""
        if not self.coordinator.data.power_on:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="tv_off"
            )
        try:
            await self._async_switch()
        except TizenError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="switch_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        await asyncio.sleep(SWITCH_DELAY)
        await self.coordinator.async_request_refresh()


class SwitchToTvButton(SwitchButton):
    """Switches to the TV's own content."""

    async def _async_switch(self) -> None:
        await self.coordinator.client.async_send_key("KEY_TV")


class SwitchToHdmiButton(SwitchButton):
    """Switches to the HDMI input."""

    async def _async_switch(self) -> None:
        client = self.coordinator.client
        if source_id := self.coordinator.hdmi_source_id:
            try:
                await client.async_select_input(source_id)
            except TizenCommandError:
                pass  # The TV does not support the direct command.
            else:
                return
        await client.async_send_key("KEY_HDMI")
