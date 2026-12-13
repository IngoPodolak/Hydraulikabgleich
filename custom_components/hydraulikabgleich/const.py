"""Konstanten für den Hydraulikabgleich."""

DOMAIN = "hydraulikabgleich"
VERSION = "0.1.0"

STORAGE_KEY = f"{DOMAIN}.projekt"
STORAGE_VERSION = 1

PANEL_URL_PATH = "hydraulikabgleich"
PANEL_TITLE = "Hydraulikabgleich"
PANEL_ICON = "mdi:radiator"
PANEL_ELEMENT = "hydraulikabgleich-panel"
STATIC_URL = "/hydraulikabgleich_static"

DATA_STATIC_REGISTERED = f"{DOMAIN}_static_registered"
DATA_WS_REGISTERED = f"{DOMAIN}_ws_registered"

SIGNAL_UPDATED = f"{DOMAIN}_aktualisiert"
