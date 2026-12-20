"""Input sensor for Tizen Link."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TizenLinkConfigEntry
from .entity import TizenLinkEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TizenLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the input sensor."""
    async_add_entities([TizenInputSensor(entry.runtime_data, "input")])


class TizenInputSensor(TizenLinkEntity, SensorEntity):
    """Shows which input is on screen."""

    _attr_icon = "mdi:video-input-hdmi"

    @property
    def native_value(self) -> str | None:
        """Return the port on screen."""
        return self._input

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the name of the input on the TV."""
        return {"title": self._active_input.title if self._active_input else None}
