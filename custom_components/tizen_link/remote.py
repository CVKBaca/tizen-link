"""Remote control of Tizen Link: sends keys."""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import Any

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_NUM_REPEATS,
    DEFAULT_DELAY_SECS,
    RemoteEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import TizenLinkConfigEntry
from .entity import TizenLinkEntity

PARALLEL_UPDATES = 1

KEY_PATTERN = re.compile(r"KEY_[A-Z0-9_]+")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TizenLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the remote control."""
    async_add_entities([TizenRemote(entry.runtime_data, "remote")])


class TizenRemote(TizenLinkEntity, RemoteEntity):
    """The remote control of the TV."""

    _attr_name = None

    @property
    def is_on(self) -> bool:
        """Return whether the TV is on."""
        return self.coordinator.data.power_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the TV on."""
        await self._async_run(self.coordinator.async_set_power(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the TV off."""
        await self._async_run(self.coordinator.async_set_power(False))

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        """Press keys such as KEY_HOME."""
        keys = list(command)
        for key in keys:
            if not KEY_PATTERN.fullmatch(key):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_key",
                    translation_placeholders={"key": key},
                )
        await self._async_switch(
            self.coordinator.client.async_send_keys(
                keys * kwargs.get(ATTR_NUM_REPEATS, 1),
                kwargs.get(ATTR_DELAY_SECS, DEFAULT_DELAY_SECS),
            ),
            0,
        )
