# Tizen Link

Local Home Assistant integration for Samsung Tizen TVs. No cloud, no app on the TV.

**Status:** early development, expect changes.

## What it does

**Media player** with the power state, turning on and off and the sources `TV` and `HDMI`
(with port numbers if the TV has more HDMI devices).

**Sensor** with the input that is really on screen:

| State | Meaning |
|---|---|
| `HDMI3` | the TV shows this port; the attribute `title` holds its name on the TV |
| `TV` | the TV shows its own content: an app, the home screen or the tuner |
| `unknown` | the TV is off or does not report its inputs |

**Buttons** that help when HDMI-CEC does not switch by itself:

- **Switch to HDMI** switches directly to the HDMI input (the only one, or the last one used).
  If the TV refuses, it presses `KEY_HDMI`.
- **Switch to TV** opens the home screen (`KEY_HOME`).

### Turning on and off

The TV is controlled by the key `KEY_POWER`. It is a toggle, so it is sent only when the TV reports the
opposite state. If the TV does not turn on, a Wake-on-LAN packet follows. Turning on needs the setting
*Power On with Mobile* on the TV.

## How it works

- `http://<tv>:8001/api/v2/` tells whether the TV is on
- the `com.samsung.tv.mobilebff` WebSocket channel on port 8002 lists the inputs and the active one

Samsung does not document this channel, so a TV update can break it. The JSON-RPC "IP Remote"
API (port 1516) is not used: it keeps reporting the last HDMI port while an app is on screen.

## Tested TVs

| Model | Year | Reading the input | Switching | Turning on and off |
|---|---|---|---|---|
| QN85D | 2024 | works | works | not tested yet |

The channel should exist on TVs from 2022 and newer. Reports about other models are welcome.

This project is not affiliated with Samsung.

## Installation

1. In the Home Assistant Marketplace (HACS) add `https://github.com/CVKBaca/tizen-link` as a custom
   repository of the type *Integration*, download **Tizen Link** and restart Home Assistant.
   Without HACS, copy `custom_components/tizen_link` to your `custom_components` folder.
2. Turn the TV on.
3. Go to *Settings → Devices & services → Add integration → Tizen Link* and enter the address of the TV.
4. If the TV asks for access, allow it within 30 seconds.

## Tests

`python3 -m unittest discover tests` needs neither Home Assistant nor a TV, both are simulated.

## Credits

The `mobilebff` channel was found thanks to
[samsung-tizen-local](https://github.com/molhamalnasr/samsung-tizen-local). The code here is written from scratch.
