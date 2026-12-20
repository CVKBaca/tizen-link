"""Constants for Tizen Link."""

from datetime import timedelta

DOMAIN = "tizen_link"

CLIENT_NAME = "Home Assistant Tizen Link"
SCAN_INTERVAL = timedelta(seconds=5)

# The TV is on and shows its own content: an app, the home screen or the tuner.
INPUT_TV = "TV"

CONF_APPS = "apps"
CONF_VOLUME_ENTITY = "volume_entity"

# Apps looked for on the TV; others can be added in the options.
KNOWN_APPS = {
    "111299001912": "YouTube",
    "3201907018807": "Netflix",
    "3201901017640": "Disney+",
    "3201910019365": "Prime Video",
    "3201606009684": "Spotify",
    "xvvl3S1bvH.TizenBrewStandalone": "TizenBrew",
    # Jellyfin from the Samsung store, then the version installed from GitHub.
    "3202007021208": "Jellyfin",
    "AprZAARz4r.Jellyfin": "Jellyfin",
}


def parse_app(value: str) -> tuple[str, str] | None:
    """Return the name and the identifier of an app from the options.

    It is an identifier of a known app, or `Name=identifier`.
    """
    name, separator, app_id = value.partition("=")
    if not separator:
        name, app_id = KNOWN_APPS.get(value.strip(), ""), value
    name, app_id = name.strip(), app_id.strip()
    return (name, app_id) if name and app_id else None
