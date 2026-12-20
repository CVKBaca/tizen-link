"""Constants for Tizen Link."""

from datetime import timedelta

DOMAIN = "tizen_link"

CLIENT_NAME = "Home Assistant Tizen Link"
SCAN_INTERVAL = timedelta(seconds=5)

# The TV is on and shows its own content: an app, the home screen or the tuner.
INPUT_TV = "TV"
