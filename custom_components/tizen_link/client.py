"""Local client for Samsung Tizen TVs (no Home Assistant imports).

Uses the TV's own WebSocket API on port 8002. The `mobilebff` channel is not
documented by Samsung; unlike other local APIs it reports whether an input is
really on screen, also when a TV app covers the last used HDMI port.

The pairing token is part of the WebSocket URL, so errors never include the URL.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import dataclass
from html import unescape
import json
import re
import socket
import ssl
import time
from typing import Any
from urllib.parse import quote
import uuid
from xml.etree import ElementTree as ET

import aiohttp

DLNA_PORT = 9197
REST_PORT = 8001
WS_PORT = 8002

CHANNEL_INPUTS = "com.samsung.tv.mobilebff"
CHANNEL_REMOTE = "samsung.remote.control"
EVENT_INPUTS = "/sec/tv/appdata/mobilebff"

SOURCE_PREFIX = "s/source.layer."
# Media servers are listed among the inputs, but they are not inputs.
IGNORED_LAYERS = {"dlna"}

REQUEST_TIMEOUT = 6.0
# The volume and the open app are not essential, they must not delay the rest.
VOLUME_TIMEOUT = 2.0
APP_TIMEOUT = 2.0
# The TV answers only after the user confirms the pairing prompt.
PAIRING_TIMEOUT = 35.0
MAC_PATTERN = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")

RENDERING_CONTROL = "urn:schemas-upnp-org:service:RenderingControl:1"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"

# Some models never send `ms.channel.ready`.
READY_GRACE = 1.5


class TizenError(Exception):
    """Base error."""


class TizenConnectionError(TizenError):
    """The TV cannot be reached or closed the connection."""


class TizenAuthError(TizenError):
    """The TV did not allow access."""


class TizenCommandError(TizenError):
    """The TV does not support or refused a command."""


@dataclass(frozen=True, slots=True)
class TvInfo:
    """Basic device information, available without pairing."""

    device_id: str
    name: str
    model: str
    power_on: bool
    mac: str | None = None


@dataclass(frozen=True, slots=True)
class TvInput:
    """One physical input of the TV."""

    source_id: str
    port: str
    title: str
    active: bool


@dataclass(frozen=True, slots=True)
class TvVolume:
    """Volume of the TV, 0 to 100."""

    level: int
    muted: bool


@dataclass(frozen=True, slots=True)
class TvApp:
    """State of an app.

    `visible` belongs to the app opened last; some apps keep it on the home
    screen. `running` is also true for apps in the background or preloaded.
    """

    running: bool
    visible: bool


def parse_info(payload: Any) -> TvInfo:
    """Parse the reply of the REST endpoint."""
    device = payload.get("device") if isinstance(payload, dict) else None
    if not isinstance(device, dict):
        raise TizenCommandError("Unexpected device information")
    device_id = device.get("duid") or device.get("id")
    if not device_id:
        raise TizenCommandError("Device information without an identifier")
    mac = str(device.get("wifiMac") or "").lower()
    return TvInfo(
        device_id=str(device_id).removeprefix("uuid:"),
        # The TV sends the name with HTML entities.
        name=unescape(str(device.get("name") or "Samsung TV")),
        model=str(device.get("modelName") or ""),
        # Older models do not report PowerState and answer only when they are on.
        power_on=device.get("PowerState", "on") == "on",
        mac=mac if MAC_PATTERN.fullmatch(mac) else None,
    )


def parse_inputs(payload: Any) -> tuple[TvInput, ...]:
    """Parse the list of inputs, skipping everything that is not an input."""
    if not isinstance(payload, list):
        raise TizenCommandError("Unexpected list of inputs")
    inputs: list[TvInput] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        source_id = item.get("sourceId")
        if not isinstance(source_id, str) or not source_id.startswith(SOURCE_PREFIX):
            continue
        layer, _, port = source_id.removeprefix(SOURCE_PREFIX).partition("@")
        if not port or layer in IGNORED_LAYERS:
            continue
        # Titles contain non-breaking spaces; split() normalizes them.
        title = " ".join(str(item.get("title") or "").split())
        inputs.append(
            TvInput(
                source_id=source_id,
                port=port,
                title=title or port,
                active=str(item.get("currentSource")).lower() == "true",
            )
        )
    return tuple(inputs)


def find_volume_path(description: bytes) -> str:
    """Find the control address of the volume in the DLNA description."""
    try:
        for service in ET.fromstring(description).iterfind(".//{*}service"):
            if service.findtext("{*}serviceType") == RENDERING_CONTROL:
                path = (service.findtext("{*}controlURL") or "").strip()
                # Only a path on the TV itself is accepted.
                if path.startswith("/") and not path.startswith("//"):
                    return path
    except ET.ParseError:
        pass
    raise TizenCommandError("The TV does not offer its volume")


def send_magic_packet(mac: str) -> None:
    """Broadcast a Wake-on-LAN packet."""
    packet = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, ("255.255.255.255", 9))


def _ssl_context() -> ssl.SSLContext:
    """TVs use a self-signed certificate and, on some models, weak keys."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.set_ciphers("DEFAULT:@SECLEVEL=0")
    return context


class TizenClient:
    """Client holding one connection to the inputs channel."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        *,
        client_name: str,
        token: str | None = None,
        on_token: Callable[[str], None] | None = None,
        dlna_port: int = DLNA_PORT,
        rest_port: int = REST_PORT,
        ws_port: int = WS_PORT,
        use_tls: bool = True,
    ) -> None:
        self._session = session
        self._host = host
        self._name = base64.b64encode(client_name.encode()).decode()
        self._token = token
        self._on_token = on_token
        self._rest_url = f"http://{host}:{rest_port}/api/v2/"
        self._dlna_url = f"http://{host}:{dlna_port}"
        self._volume_path: str | None = None
        scheme = "wss" if use_tls else "ws"
        self._ws_url = f"{scheme}://{host}:{ws_port}/api/v2/channels/"
        self._ssl: ssl.SSLContext | bool = _ssl_context() if use_tls else True
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._lock = asyncio.Lock()

    @property
    def token(self) -> str | None:
        """Return the pairing token."""
        return self._token

    async def async_get_info(self) -> TvInfo:
        """Read device information; raises TizenConnectionError when the TV is off."""
        try:
            async with self._session.get(
                self._rest_url, timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)
            ) as response:
                response.raise_for_status()
                payload = await response.json(content_type=None)
        except (aiohttp.ClientError, OSError, TimeoutError):
            raise TizenConnectionError(f"{self._host} is not reachable") from None
        except ValueError:
            raise TizenCommandError(f"{self._host} sent invalid data") from None
        return parse_info(payload)

    async def async_get_inputs(self) -> tuple[TvInput, ...]:
        """Read the inputs; the first call shows the pairing prompt on the TV."""
        return parse_inputs(await self._async_command("get.extsources"))

    async def async_select_input(self, source_id: str) -> None:
        """Switch the TV to an input."""
        await self._async_command("launch.extsource", {"requestId": source_id})

    async def async_has_app(self, app_id: str) -> bool:
        """Tell whether an app is installed; it does not need pairing."""
        return (await self._async_app("GET", app_id))[0] == 200

    async def async_get_app(self, app_id: str) -> TvApp | None:
        """Read the state of an app, None when it is not installed."""
        status, body = await self._async_app("GET", app_id, APP_TIMEOUT)
        if status == 404:
            return None
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        if status != 200 or not isinstance(payload, dict):
            raise TizenCommandError(f"Unexpected state of an app (status {status})")
        return TvApp(payload.get("running") is True, payload.get("visible") is True)

    async def async_launch_app(self, app_id: str) -> None:
        """Open an app."""
        status, _ = await self._async_app("POST", app_id)
        if status != 200:
            raise TizenCommandError(f"The app was not opened (status {status})")

    async def _async_app(
        self, method: str, app_id: str, timeout: float | None = None
    ) -> tuple[int, bytes]:
        try:
            async with self._session.request(
                method,
                f"{self._rest_url}applications/{quote(app_id, safe='')}",
                timeout=aiohttp.ClientTimeout(total=timeout or REQUEST_TIMEOUT),
            ) as response:
                return response.status, await response.read()
        except (aiohttp.ClientError, OSError, TimeoutError):
            raise TizenConnectionError(f"{self._host} is not reachable") from None

    async def async_get_volume(self) -> TvVolume:
        """Read the volume of the TV itself."""
        level = await self._async_volume("GetVolume", "CurrentVolume")
        muted = await self._async_volume("GetMute", "CurrentMute")
        try:
            return TvVolume(int(level), muted.strip().lower() in ("1", "true"))
        except ValueError:
            raise TizenCommandError("Unexpected volume") from None

    async def async_set_volume(self, level: int) -> None:
        """Set the volume, 0 to 100."""
        await self._async_volume("SetVolume", DesiredVolume=str(level))

    async def async_set_mute(self, muted: bool) -> None:
        """Mute or unmute the TV."""
        await self._async_volume("SetMute", DesiredMute=str(int(muted)))

    async def _async_volume(
        self, action: str, result: str | None = None, **arguments: str
    ) -> str:
        """Call the DLNA volume service and return one value of the reply."""
        timeout = aiohttp.ClientTimeout(total=VOLUME_TIMEOUT)
        envelope = ET.Element(f"{{{SOAP}}}Envelope")
        body = ET.SubElement(envelope, f"{{{SOAP}}}Body")
        call = ET.SubElement(body, f"{{{RENDERING_CONTROL}}}{action}")
        for name, value in (
            {"InstanceID": "0", "Channel": "Master"} | arguments
        ).items():
            ET.SubElement(call, name).text = value
        try:
            if self._volume_path is None:
                async with self._session.request(
                    "GET", f"{self._dlna_url}/dmr", timeout=timeout
                ) as response:
                    response.raise_for_status()
                    self._volume_path = find_volume_path(await response.read())
            async with self._session.request(
                "POST",
                self._dlna_url + self._volume_path,
                data=ET.tostring(envelope),
                headers={
                    "Content-Type": 'text/xml; charset="utf-8"',
                    "SOAPAction": f'"{RENDERING_CONTROL}#{action}"',
                },
                timeout=timeout,
            ) as response:
                if response.status != 200:
                    raise TizenCommandError(
                        f"{self._host} refused {action} (status {response.status})"
                    )
                reply = await response.read()
        except (aiohttp.ClientError, OSError, TimeoutError):
            raise TizenConnectionError(f"{self._host} did not answer {action}") from None
        if result is None:
            return ""
        try:
            return ET.fromstring(reply).findtext(f".//{result}") or ""
        except ET.ParseError:
            raise TizenCommandError("Unexpected volume") from None

    async def async_send_key(self, key: str) -> None:
        """Press a key of the remote control."""
        await self.async_send_keys([key])

    async def async_send_keys(self, keys: list[str], delay: float = 0.5) -> None:
        """Press keys one after another."""
        ws = await self._async_open(CHANNEL_REMOTE)
        try:
            for index, key in enumerate(keys):
                if index:
                    await asyncio.sleep(delay)
                await ws.send_json(
                    {
                        "method": "ms.remote.control",
                        "params": {
                            "Cmd": "Click",
                            "DataOfCmd": key,
                            "Option": "false",
                            "TypeOfRemote": "SendRemoteKey",
                        },
                    }
                )
            # The TV does not confirm keys and may drop them if the channel closes at once.
            await asyncio.sleep(0.5)
        except (aiohttp.ClientError, OSError):
            raise TizenConnectionError(f"{self._host} closed the connection") from None
        finally:
            await ws.close()

    async def async_close(self) -> None:
        """Close the connection."""
        async with self._lock:
            await self._async_drop()

    async def _async_drop(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            await ws.close()

    async def _async_command(
        self, command: str, params: dict[str, Any] | None = None
    ) -> Any:
        async with self._lock:
            reused = self._ws is not None and not self._ws.closed
            try:
                return await self._async_request(command, params)
            except TizenConnectionError:
                await self._async_drop()
                if not reused:
                    raise
            except BaseException:
                # A late reply must not stay in the connection for the next command.
                await self._async_drop()
                raise
            # The kept connection was stale, try once more with a new one.
            try:
                return await self._async_request(command, params)
            except BaseException:
                await self._async_drop()
                raise

    async def _async_request(self, command: str, params: dict[str, Any] | None) -> Any:
        if self._ws is None or self._ws.closed:
            self._ws = await self._async_open(CHANNEL_INPUTS)
        ws = self._ws
        sequence = uuid.uuid4().hex
        request = {
            "version": "0.2",
            "id": command,
            "seqId": sequence,
            "lastUpdated": "",
            "params": params or {},
            "timeout": int(REQUEST_TIMEOUT * 1000),
        }
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                await ws.send_json(
                    {
                        "method": "ms.channel.emit",
                        "params": {
                            "event": EVENT_INPUTS,
                            "to": "host",
                            "data": json.dumps(request),
                        },
                    }
                )
                while True:
                    frame = await self._async_receive(ws)
                    if frame.get("event") != EVENT_INPUTS:
                        continue
                    data = frame.get("data")
                    if isinstance(data, str):
                        try:
                            data = json.loads(data)
                        except ValueError:
                            continue
                    if isinstance(data, dict) and data.get("seqId") == sequence:
                        break
        except TimeoutError:
            raise TizenConnectionError(
                f"{self._host} did not answer {command}"
            ) from None
        except (aiohttp.ClientError, OSError):
            raise TizenConnectionError(f"{self._host} closed the connection") from None
        if str(data.get("statusCode")) != "100":
            raise TizenCommandError(
                f"{self._host} refused {command} (status {data.get('statusCode')})"
            )
        return data.get("response")

    async def _async_open(self, channel: str) -> aiohttp.ClientWebSocketResponse:
        """Open a channel and wait until the TV allows access."""
        params = {"name": self._name}
        if self._token:
            params["token"] = self._token
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                ws = await self._session.ws_connect(
                    self._ws_url + channel, params=params, ssl=self._ssl
                )
        except (aiohttp.ClientError, OSError, TimeoutError):
            raise TizenConnectionError(f"Cannot connect to {self._host}") from None

        try:
            await self._async_handshake(ws)
        except BaseException:
            await ws.close()
            raise
        return ws

    async def _async_handshake(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        connected = False
        deadline = time.monotonic() + PAIRING_TIMEOUT
        while True:
            wait = READY_GRACE if connected else deadline - time.monotonic()
            try:
                async with asyncio.timeout(max(wait, 0)):
                    frame = await self._async_receive(ws)
            except TimeoutError:
                if connected:
                    return
                raise TizenAuthError(
                    f"Access was not confirmed on {self._host}"
                ) from None
            event = frame.get("event")
            if event == "ms.channel.connect":
                connected = True
                self._store_token(frame.get("data"))
            elif event == "ms.channel.ready" and connected:
                return
            elif event in ("ms.channel.unauthorized", "ms.channel.timeOut"):
                raise TizenAuthError(f"Access was denied by {self._host}")

    def _store_token(self, data: Any) -> None:
        token = data.get("token") if isinstance(data, dict) else None
        if token and str(token) != self._token:
            self._token = str(token)
            if self._on_token is not None:
                self._on_token(self._token)

    async def _async_receive(
        self, ws: aiohttp.ClientWebSocketResponse
    ) -> dict[str, Any]:
        message = await ws.receive()
        if message.type is aiohttp.WSMsgType.TEXT:
            try:
                frame = json.loads(message.data)
            except ValueError:
                return {}
            return frame if isinstance(frame, dict) else {}
        if message.type is aiohttp.WSMsgType.BINARY:
            return {}
        raise TizenConnectionError(f"{self._host} closed the connection")
