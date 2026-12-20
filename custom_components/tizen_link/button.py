"""Buttons of Tizen Link that switch between TV and HDMI."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TizenLinkConfigEntry
from .entity import TizenLinkEntity

PARALLEL_UPDATES = 1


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


class SwitchToTvButton(TizenLinkEntity, ButtonEntity):
    """Switches to the TV's own content."""

    async def async_press(self) -> None:
        """Press the button."""
        await self._async_switch(self._async_to_tv())


class SwitchToHdmiButton(TizenLinkEntity, ButtonEntity):
    """Switches to the HDMI input."""

    async def async_press(self) -> None:
        """Press the button."""
        await self._async_switch(self._async_to_hdmi())
