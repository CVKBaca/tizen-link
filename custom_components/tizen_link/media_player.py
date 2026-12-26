"""Media player of Tizen Link: power, inputs, apps and volume."""

from __future__ import annotations

from typing import Any

from homeassistant.components.media_player import (
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_VOLUME_DOWN,
    SERVICE_VOLUME_MUTE,
    SERVICE_VOLUME_SET,
    SERVICE_VOLUME_UP,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import CONF_VOLUME_ENTITY, DOMAIN, INPUT_TV
from .coordinator import TizenLinkConfigEntry, TizenLinkCoordinator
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
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
    )

    def __init__(self, coordinator: TizenLinkCoordinator, key: str) -> None:
        """Initialize the media player."""
        super().__init__(coordinator, key)
        # A receiver that plays the sound of the TV.
        self._receiver: str | None = coordinator.config_entry.options.get(
            CONF_VOLUME_ENTITY
        )

    async def async_added_to_hass(self) -> None:
        """Follow the volume of the receiver."""
        await super().async_added_to_hass()
        if self._receiver:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._receiver], self._receiver_changed
                )
            )

    @callback
    def _receiver_changed(self, _event: Any) -> None:
        self.async_write_ha_state()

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
        inputs = [INPUT_TV, *(ports if len(ports) > 1 else [SOURCE_HDMI])]
        return inputs + [name for name in self.coordinator.apps if name not in inputs]

    @property
    def source(self) -> str | None:
        """Return the input on screen."""
        current = self._input
        if current in self._hdmi_ports and len(self._hdmi_ports) == 1:
            return SOURCE_HDMI
        return current

    @property
    def app_id(self) -> str | None:
        """Return the identifier of the app opened last."""
        app = self.coordinator.data.app
        return app.app_id if app else None

    @property
    def app_name(self) -> str | None:
        """Return the name of the app opened last."""
        app = self.coordinator.data.app
        return app.name if app else None

    async def _async_launch(self, app_id: str) -> None:
        await self.coordinator.client.async_launch_app(app_id)
        self.coordinator.app_launched(app_id)

    async def async_select_source(self, source: str) -> None:
        """Switch to an input or open an app."""
        if source == INPUT_TV:
            await self._async_switch(self._async_to_tv())
        elif source == SOURCE_HDMI:
            await self._async_switch(self._async_to_hdmi())
        elif source_id := self._hdmi_ports.get(source):
            await self._async_switch(
                self.coordinator.client.async_select_input(source_id)
            )
        elif app_id := self.coordinator.apps.get(source):
            await self._async_switch(self._async_launch(app_id))
        else:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown_source",
                translation_placeholders={"source": source},
            )

    def _receiver_attribute(self, name: str) -> Any:
        state = self.hass.states.get(self._receiver)
        return state.attributes.get(name) if state else None

    @property
    def volume_level(self) -> float | None:
        """Return the volume, 0 to 1."""
        if self._receiver:
            return self._receiver_attribute(ATTR_MEDIA_VOLUME_LEVEL)
        volume = self.coordinator.data.volume
        return volume.level / 100 if volume else None

    @property
    def is_volume_muted(self) -> bool | None:
        """Return whether the sound is muted."""
        if self._receiver:
            return self._receiver_attribute(ATTR_MEDIA_VOLUME_MUTED)
        volume = self.coordinator.data.volume
        return volume.muted if volume else None

    async def _async_receiver(self, service: str, **data: Any) -> None:
        await self.hass.services.async_call(
            MEDIA_PLAYER_DOMAIN,
            service,
            {ATTR_ENTITY_ID: self._receiver, **data},
            blocking=True,
            context=self._context,
        )

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume."""
        if self._receiver:
            await self._async_receiver(
                SERVICE_VOLUME_SET, **{ATTR_MEDIA_VOLUME_LEVEL: volume}
            )
            return
        await self._async_switch(
            self.coordinator.client.async_set_volume(round(volume * 100)), 0
        )

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        if self._receiver:
            await self._async_receiver(
                SERVICE_VOLUME_MUTE, **{ATTR_MEDIA_VOLUME_MUTED: mute}
            )
            return
        await self._async_switch(self.coordinator.client.async_set_mute(mute), 0)

    async def async_volume_up(self) -> None:
        """Turn the volume up."""
        if self._receiver:
            await self._async_receiver(SERVICE_VOLUME_UP)
            return
        await self._async_switch(self.coordinator.client.async_send_key("KEY_VOLUP"), 0)

    async def async_volume_down(self) -> None:
        """Turn the volume down."""
        if self._receiver:
            await self._async_receiver(SERVICE_VOLUME_DOWN)
            return
        await self._async_switch(
            self.coordinator.client.async_send_key("KEY_VOLDOWN"), 0
        )

    async def async_turn_on(self) -> None:
        """Turn the TV on."""
        await self._async_run(self.coordinator.async_set_power(True))

    async def async_turn_off(self) -> None:
        """Turn the TV off."""
        await self._async_run(self.coordinator.async_set_power(False))
