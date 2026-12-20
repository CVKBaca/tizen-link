"""Tests against a simulated TV."""

import asyncio
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).parent))

import stubs

client, coordinator, button, sensor = stubs.load()
client.REQUEST_TIMEOUT = 0.3
client.PAIRING_TIMEOUT = 0.3
client.READY_GRACE = 0.1
button.SWITCH_DELAY = 0

HDMI3 = "s/source.layer.hdmi@HDMI3"


class FakeTv:
    """Plays the role of the HTTP session and the TV."""

    def __init__(self):
        self.active = "HDMI3"
        self.mode = "ok"
        self.power = "on"
        self.reachable = True
        self.drop = False
        self.status = "100"
        self.channels = []
        self.tokens = []
        self.commands = []
        self.keys = []

    def get(self, _url, timeout):
        return FakeResponse(self)

    async def ws_connect(self, url, params, ssl):
        if not self.reachable:
            raise stubs.ClientError(f"{url} token=SECRET")
        self.channels.append(url.rsplit("/", 1)[1])
        self.tokens.append(params.get("token"))
        ws = FakeSocket(self)
        if self.mode == "deny":
            ws.push({"event": "ms.channel.unauthorized"})
        elif self.mode != "silent":
            ws.push({"event": "ms.channel.connect", "data": {"token": "SECRET"}})
            if self.mode != "no_ready":
                ws.push({"event": "ms.channel.ready"})
        return ws


class FakeResponse:
    def __init__(self, tv):
        self.tv = tv

    async def __aenter__(self):
        if not self.tv.reachable:
            raise stubs.ClientError
        return self

    async def __aexit__(self, *_):
        pass

    def raise_for_status(self):
        pass

    async def json(self, content_type):
        device = {"duid": "uuid:abc", "name": "TV", "PowerState": self.tv.power}
        return {"device": device}


class FakeSocket:
    def __init__(self, tv):
        self.tv = tv
        self.closed = False
        self.queue = asyncio.Queue()

    def push(self, frame):
        self.queue.put_nowait(
            types.SimpleNamespace(type=stubs.WSMsgType.TEXT, data=json.dumps(frame))
        )

    async def receive(self):
        return await self.queue.get()

    async def close(self):
        self.closed = True

    async def send_json(self, frame):
        tv = self.tv
        if frame["method"] == "ms.remote.control":
            tv.keys.append(frame["params"]["DataOfCmd"])
            return
        request = json.loads(frame["params"]["data"])
        tv.commands.append((request["id"], request["params"]))
        if tv.drop:
            tv.drop = False
            self.queue.put_nowait(
                types.SimpleNamespace(type=stubs.WSMsgType.CLOSED, data=None)
            )
            return
        if tv.mode == "mute":
            return
        self.push({"event": "ms.channel.clientConnect"})
        inputs = [
            {
                "sourceId": f"s/source.layer.{layer}@{port}",
                "title": title,
                "currentSource": str(port == tv.active).lower(),
            }
            for layer, port, title in (
                ("tv", "TV", "TV"),
                ("hdmi", "HDMI3", "Sound\xa0system"),
                ("dlna", "DLNA/x", "Media server"),
            )
        ]
        reply = {
            "seqId": request["seqId"],
            "statusCode": tv.status,
            "response": [*inputs, {"sourceId": "s/storage.tile@X"}, 5],
        }
        self.push({"event": client.EVENT_INPUTS, "data": json.dumps(reply)})


class ClientTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tv = FakeTv()
        self.saved = []
        self.client = self.new_client()

    def new_client(self):
        return client.TizenClient(
            self.tv, "host", client_name="test", on_token=self.saved.append
        )

    async def assert_error(self, error, call):
        with self.assertRaises(error) as caught:
            await call
        self.assertNotIn("SECRET", str(caught.exception))

    async def test_inputs(self):
        inputs = await self.client.async_get_inputs()
        self.assertEqual(
            [(i.port, i.title, i.active) for i in inputs],
            [("TV", "TV", False), ("HDMI3", "Sound system", True)],
        )
        self.tv.active = None
        inputs = await self.client.async_get_inputs()
        self.assertFalse(any(i.active for i in inputs))
        self.assertEqual(len(self.tv.channels), 1)
        self.assertEqual(self.saved, ["SECRET"])

    async def test_commands(self):
        await self.client.async_select_input(HDMI3)
        self.assertEqual(
            self.tv.commands, [("launch.extsource", {"requestId": HDMI3})]
        )
        await self.client.async_send_key("KEY_TV")
        self.assertEqual(self.tv.keys, ["KEY_TV"])
        self.assertEqual(self.tv.channels[-1], client.CHANNEL_REMOTE)
        self.assertEqual(self.tv.tokens, [None, "SECRET"])

    async def test_reconnects(self):
        await self.client.async_get_inputs()
        self.tv.drop = True
        await self.client.async_get_inputs()
        self.assertEqual(len(self.tv.channels), 2)

    async def test_errors(self):
        self.tv.status = "400"
        await self.assert_error(
            client.TizenCommandError, self.client.async_get_inputs()
        )
        self.tv.status = "100"
        self.tv.mode = "mute"
        await self.assert_error(
            client.TizenConnectionError, self.client.async_get_inputs()
        )
        self.tv.mode = "no_ready"
        await self.client.async_get_inputs()
        for self.tv.mode in ("deny", "silent"):
            await self.assert_error(
                client.TizenAuthError, self.new_client().async_get_inputs()
            )

    async def test_power(self):
        info = await self.client.async_get_info()
        self.assertEqual((info.device_id, info.power_on), ("abc", True))
        self.tv.power = "standby"
        self.assertFalse((await self.client.async_get_info()).power_on)
        self.tv.reachable = False
        await self.assert_error(
            client.TizenConnectionError, self.client.async_get_info()
        )
        await self.assert_error(
            client.TizenConnectionError, self.client.async_get_inputs()
        )


def tv_input(port, active=False):
    return client.TvInput(f"s/source.layer.hdmi@{port}", port, port, active)


class EntityTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        entry = types.SimpleNamespace(
            data={"host": "host"}, unique_id="abc", entry_id="entry", title="TV"
        )
        self.coordinator = coordinator.TizenLinkCoordinator(None, entry)
        self.client = self.coordinator.client = AsyncMock()
        self.sensor = sensor.TizenInputSensor(self.coordinator, "input")
        self.to_tv = button.SwitchToTvButton(self.coordinator, "switch_to_tv")
        self.to_hdmi = button.SwitchToHdmiButton(self.coordinator, "switch_to_hdmi")

    async def update(self, *inputs, power_on=True):
        self.client.async_get_info.return_value = client.TvInfo(
            "abc", "TV", "", power_on
        )
        self.client.async_get_inputs.return_value = inputs
        await self.coordinator.async_request_refresh()

    async def test_sensor(self):
        await self.update(tv_input("TV"), tv_input("HDMI3", True))
        self.assertEqual(self.sensor.native_value, "HDMI3")
        await self.update(tv_input("TV"), tv_input("HDMI3"))
        self.assertEqual(self.sensor.native_value, "TV")
        await self.update(power_on=False)
        self.assertIsNone(self.sensor.native_value)

    async def test_buttons(self):
        await self.update(tv_input("TV"), tv_input("HDMI3"))
        await self.to_hdmi.async_press()
        self.client.async_select_input.assert_awaited_once_with(HDMI3)
        self.client.async_send_key.assert_not_awaited()
        await self.to_tv.async_press()
        self.client.async_send_key.assert_awaited_once_with("KEY_TV")

    async def test_hdmi_fallback(self):
        await self.update(tv_input("HDMI3"))
        self.client.async_select_input.side_effect = client.TizenCommandError
        await self.to_hdmi.async_press()
        self.client.async_send_key.assert_awaited_once_with("KEY_HDMI")

    async def test_button_errors(self):
        await self.update(tv_input("HDMI3"))
        self.client.async_select_input.side_effect = client.TizenConnectionError
        with self.assertRaises(stubs.HomeAssistantError) as caught:
            await self.to_hdmi.async_press()
        self.assertEqual(caught.exception.translation_key, "switch_failed")
        await self.update(power_on=False)
        with self.assertRaises(stubs.HomeAssistantError) as caught:
            await self.to_tv.async_press()
        self.assertEqual(caught.exception.translation_key, "tv_off")

    async def test_more_hdmi_inputs(self):
        await self.update(tv_input("HDMI1"), tv_input("HDMI3"))
        self.assertIsNone(self.coordinator.hdmi_source_id)
        await self.update(tv_input("HDMI1"), tv_input("HDMI3", True))
        await self.update(tv_input("HDMI1"), tv_input("HDMI3"))
        self.assertEqual(self.coordinator.hdmi_source_id, HDMI3)

    async def test_access_refused(self):
        await self.update(tv_input("HDMI3"))
        self.client.async_get_inputs.side_effect = client.TizenAuthError
        with self.assertRaises(stubs.ConfigEntryAuthFailed):
            await self.coordinator.async_request_refresh()


if __name__ == "__main__":
    unittest.main()
