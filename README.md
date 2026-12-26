# Tizen Link

Local Home Assistant integration for Samsung Tizen TVs. No cloud, no app on the TV.

**Status:** early development, expect changes.

## Why

I wrote this integration, with the help of Claude, to solve problems I had with the original `samsungtv`
integration and my TV, a Samsung QE85QN85D:

- it does not report which input is active, so Home Assistant could not tell a TV app from HDMI
- it could not turn the TV on by itself, an automation had to send `KEY_POWER`

## What it does

**Media player** with the power state, turning on and off, the volume and these sources:

- `TV` and `HDMI` (with port numbers if the TV has more HDMI devices)
- apps; the selected source stays `TV` while an app is open

The attributes `app_name` and `app_id` tell which app is open while the TV shows its own content:

- it is the app opened last; some apps are reported also on the home screen, until they are closed or another one
  is opened
- recognized are the apps in the options and several others (YouTube, Netflix, Disney+, Prime Video, Spotify,
  Jellyfin, Browser, Voyo.sk, JOJ Play, Skylink SK, Prima+), if they were installed when Home Assistant started
- TizenBrew is only an estimate, the TV does not report it like other apps: it is shown from its start until
  another app is opened. It is missing after a return to TizenBrew running in the background, unless it was
  opened from Home Assistant. If it stayed in the background while the TV was off, it is shown after turning
  the TV on until something else is opened

**Remote** that sends keys, for example `KEY_HOME`, with `remote.send_command`.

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

### Options

- **Apps:** well-known apps are found on the TV. Others can be added as `Name=identifier`, for example
  `TizenTube=xvvl3S1bvH.TizenBrewStandalone`, which opens TizenBrew.
- **Volume on another device:** when a receiver or a soundbar plays the sound, the volume of the TV itself
  has no effect. Choose the media player of that device and the volume is read and set there.

## How it works

- `http://<tv>:8001/api/v2/` tells whether the TV is on
- `applications/<identifier>` at the same address opens an app and tells whether it is the one opened last
- the `com.samsung.tv.mobilebff` WebSocket channel on port 8002 lists the inputs and the active one
- DLNA on port 9197 reads and sets the volume

Samsung does not document this channel, so a TV update can break it. The JSON-RPC "IP Remote"
API (port 1516) is not used: it keeps reporting the last HDMI port while an app is on screen.

## Tested TVs

| Model | Year | Reading the input | Switching | Turning on and off |
|---|---|---|---|---|
| QE85QN85D | 2024 | works | works | works |

The channel should exist on TVs from 2022 and newer. Reports about other models are welcome.

### Use together with `samsungtv`

On my TV the two integrations seem to invalidate each other's permission, so the TV may ask for access
again. Disable one of them if that happens.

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
