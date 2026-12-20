"""Minimal replacements of aiohttp and Home Assistant, enough to import the code."""

import enum
import importlib
from pathlib import Path
import sys
import types


class ClientError(Exception):
    """aiohttp.ClientError."""


class WSMsgType(enum.Enum):
    """aiohttp.WSMsgType."""

    TEXT = 1
    BINARY = 2
    CLOSED = 3


class HomeAssistantError(Exception):
    """Keeps the translation key for assertions."""

    def __init__(self, *args, translation_key=None, **_):
        super().__init__(*args)
        self.translation_key = translation_key


class ConfigEntryAuthFailed(HomeAssistantError):
    """Access was refused."""


class UpdateFailed(HomeAssistantError):
    """The update failed."""


class Generic:
    """Accepts type parameters."""

    def __class_getitem__(cls, _):
        return cls


class DataUpdateCoordinator(Generic):
    """Updates data on request."""

    def __init__(self, hass, _logger, *, config_entry, **_):
        self.hass = hass
        self.config_entry = config_entry
        self.data = None

    async def async_request_refresh(self):
        self.data = await self._async_update_data()


class CoordinatorEntity(Generic):
    """Holds the coordinator."""

    def __init__(self, coordinator):
        self.coordinator = coordinator


def _module(name, **content):
    module = types.ModuleType(name)
    module.__dict__.update(content)
    sys.modules[name] = module
    return module


def load():
    """Install the replacements and import the integration."""
    _module(
        "aiohttp",
        ClientError=ClientError,
        WSMsgType=WSMsgType,
        ClientTimeout=lambda **_: None,
        ClientSession=object,
        ClientWebSocketResponse=object,
    )
    for name in ("homeassistant", "homeassistant.components", "homeassistant.helpers"):
        _module(name).__path__ = []
    _module(
        "homeassistant.const",
        CONF_HOST="host",
        CONF_MAC="mac",
        CONF_TOKEN="token",
        ATTR_ENTITY_ID="entity_id",
        SERVICE_VOLUME_DOWN="volume_down",
        SERVICE_VOLUME_MUTE="volume_mute",
        SERVICE_VOLUME_SET="volume_set",
        SERVICE_VOLUME_UP="volume_up",
        Platform=types.SimpleNamespace(BUTTON="b", MEDIA_PLAYER="m", REMOTE="r", SENSOR="s"),
    )
    _module("homeassistant.core", HomeAssistant=object, callback=lambda func: func)
    _module(
        "homeassistant.exceptions",
        HomeAssistantError=HomeAssistantError,
        ConfigEntryAuthFailed=ConfigEntryAuthFailed,
    )
    _module("homeassistant.config_entries", ConfigEntry=Generic)
    _module("homeassistant.components.button", ButtonEntity=type("Button", (), {}))
    _module(
        "homeassistant.components.media_player",
        MediaPlayerDeviceClass=types.SimpleNamespace(TV="tv"),
        MediaPlayerEntity=type("Player", (), {}),
        MediaPlayerEntityFeature=types.SimpleNamespace(
            TURN_ON=1,
            TURN_OFF=2,
            SELECT_SOURCE=4,
            VOLUME_SET=8,
            VOLUME_STEP=16,
            VOLUME_MUTE=32,
        ),
        ATTR_MEDIA_VOLUME_LEVEL="volume_level",
        ATTR_MEDIA_VOLUME_MUTED="is_volume_muted",
        DOMAIN="media_player",
        MediaPlayerState=types.SimpleNamespace(ON="on", OFF="off"),
    )
    _module(
        "homeassistant.components.remote",
        ATTR_DELAY_SECS="delay_secs",
        ATTR_NUM_REPEATS="num_repeats",
        DEFAULT_DELAY_SECS=0.4,
        RemoteEntity=type("Remote", (), {}),
    )
    _module("homeassistant.components.sensor", SensorEntity=type("Sensor", (), {}))
    helpers = "homeassistant.helpers."
    _module(helpers + "aiohttp_client", async_get_clientsession=lambda hass: None)
    _module(helpers + "device_registry", DeviceInfo=dict)
    _module(helpers + "event", async_track_state_change_event=None)
    _module(helpers + "entity_platform", AddConfigEntryEntitiesCallback=object)
    _module(
        helpers + "update_coordinator",
        DataUpdateCoordinator=DataUpdateCoordinator,
        UpdateFailed=UpdateFailed,
        CoordinatorEntity=CoordinatorEntity,
    )
    # The package is registered by hand, its __init__ is not needed.
    path = Path(__file__).parent.parent / "custom_components" / "tizen_link"
    _module("tizen_link").__path__ = [str(path)]
    return tuple(
        importlib.import_module(f"tizen_link.{name}")
        for name in ("client", "coordinator", "entity", "button", "media_player", "sensor", "remote", "const")
    )
