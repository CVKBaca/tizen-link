"""Media player of Tizen Link: power and input."""

from __future__ import annotations

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, INPUT_TV
from .coordinator import TizenLinkConfigEntry
from .entity import TizenLinkEntity

PARALLEL_UPDATES = 1

SOURCE_HDMI = "HDMI"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TizenLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player."""
    async_add_entities([TizenMediaPlayer(entry.runtime_data, "tv")])


class TizenMediaPlayer(TizenLinkEntity, MediaPlayerEntity):
    """The TV."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    @property
    def _hdmi_ports(self) -> dict[str, str]:
        """Return identifiers of HDMI inputs by the port."""
        return {
            item.port: item.source_id
            for item in self.coordinator.data.inputs or ()
            if item.port.startswith(SOURCE_HDMI)
        }

    @property
    def state(self) -> MediaPlayerState:
        """Return the power state."""
        if self.coordinator.data.power_on:
            return MediaPlayerState.ON
        return MediaPlayerState.OFF

    @property
    def source_list(self) -> list[str]:
        """Return the inputs; a single HDMI input needs no port number."""
        ports = self._hdmi_ports
        return [INPUT_TV, *(ports if len(ports) > 1 else [SOURCE_HDMI])]

    @property
    def source(self) -> str | None:
        """Return the input on screen."""
        current = self._input
        if current in self._hdmi_ports and len(self._hdmi_ports) == 1:
            return SOURCE_HDMI
        return current

    async def async_select_source(self, source: str) -> None:
        """Switch to an input."""
        if source == INPUT_TV:
            await self._async_switch(self._async_to_tv())
        elif source == SOURCE_HDMI:
            await self._async_switch(self._async_to_hdmi())
        elif source_id := self._hdmi_ports.get(source):
            await self._async_switch(
                self.coordinator.client.async_select_input(source_id)
            )
        else:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown_source",
                translation_placeholders={"source": source},
            )

    async def async_turn_on(self) -> None:
        """Turn the TV on."""
        await self._async_run(self.coordinator.async_set_power(True))

    async def async_turn_off(self) -> None:
        """Turn the TV off."""
        await self._async_run(self.coordinator.async_set_power(False))
