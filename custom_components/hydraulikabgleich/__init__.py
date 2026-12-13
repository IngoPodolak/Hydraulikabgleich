"""Hydraulikabgleich – Berechnung und Optimierung des hydraulischen Abgleichs."""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .calc import DEFAULT_PROJECT, Databases, calculate
from .const import (
    DATA_STATIC_REGISTERED,
    DATA_WS_REGISTERED,
    DOMAIN,
    PANEL_ELEMENT,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    SIGNAL_UPDATED,
    STATIC_URL,
    STORAGE_KEY,
    STORAGE_VERSION,
    VERSION,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


class Manager:
    """Hält Projekt, Stammdaten und Ergebnisse."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.db: Databases | None = None
        self.project: dict[str, Any] = copy.deepcopy(DEFAULT_PROJECT)
        self.results: dict[str, Any] = {}

    async def async_load(self) -> None:
        self.db = await self.hass.async_add_executor_job(Databases.load)
        stored = await self.store.async_load()
        if isinstance(stored, dict) and stored.get("rooms") is not None:
            self.project = self._with_defaults(stored)
        self.results = self.calculate(self.project)

    @staticmethod
    def _with_defaults(project: dict[str, Any]) -> dict[str, Any]:
        merged = copy.deepcopy(DEFAULT_PROJECT)
        for key in ("building", "system"):
            merged[key].update(project.get(key) or {})
        merged["rooms"] = project.get("rooms") or []
        return merged

    def calculate(self, project: dict[str, Any]) -> dict[str, Any]:
        assert self.db is not None
        try:
            return calculate(self.db, project)
        except Exception as err:  # noqa: BLE001 - Eingaben kommen aus dem Panel
            _LOGGER.exception("Berechnung fehlgeschlagen")
            return {"rooms": [], "system": {"hinweise": [f"Berechnung fehlgeschlagen: {err}"]}}

    async def async_save(self, project: dict[str, Any]) -> dict[str, Any]:
        self.project = self._with_defaults(project)
        self.results = self.calculate(self.project)
        await self.store.async_save(self.project)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)
        return self.results

    @callback
    def async_recalculate(self) -> None:
        self.results = self.calculate(self.project)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    def db_payload(self) -> dict[str, Any]:
        assert self.db is not None
        return {"valves": self.db.valves, "building": self.db.building, "radiators": self.db.radiators}


def _manager(hass: HomeAssistant) -> Manager | None:
    return hass.data.get(DOMAIN)


# --------------------------------------------------------------------------- Websocket


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get"})
@websocket_api.require_admin
@callback
def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    mgr = _manager(hass)
    if mgr is None:
        connection.send_error(msg["id"], "not_loaded", "Hydraulikabgleich ist nicht eingerichtet")
        return
    connection.send_result(
        msg["id"],
        {"version": VERSION, "project": mgr.project, "results": mgr.results, "db": mgr.db_payload()},
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/calculate", vol.Required("project"): dict})
@websocket_api.require_admin
@callback
def ws_calculate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    mgr = _manager(hass)
    if mgr is None:
        connection.send_error(msg["id"], "not_loaded", "Hydraulikabgleich ist nicht eingerichtet")
        return
    connection.send_result(msg["id"], {"results": mgr.calculate(mgr._with_defaults(msg["project"]))})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/save", vol.Required("project"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    mgr = _manager(hass)
    if mgr is None:
        connection.send_error(msg["id"], "not_loaded", "Hydraulikabgleich ist nicht eingerichtet")
        return
    results = await mgr.async_save(msg["project"])
    connection.send_result(msg["id"], {"project": mgr.project, "results": results})


# --------------------------------------------------------------------------- Setup


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    if not hass.data.get(DATA_WS_REGISTERED):
        websocket_api.async_register_command(hass, ws_get)
        websocket_api.async_register_command(hass, ws_calculate)
        websocket_api.async_register_command(hass, ws_save)
        hass.data[DATA_WS_REGISTERED] = True

    async def _handle_berechnen(call: ServiceCall) -> None:
        mgr = _manager(hass)
        if mgr is not None:
            mgr.async_recalculate()

    hass.services.async_register(DOMAIN, "berechnen", _handle_berechnen)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    mgr = Manager(hass)
    await mgr.async_load()
    hass.data[DOMAIN] = mgr

    if not hass.data.get(DATA_STATIC_REGISTERED):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), False)]
        )
        hass.data[DATA_STATIC_REGISTERED] = True

    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{STATIC_URL}/hydraulikabgleich-panel.js?v={VERSION}",
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        require_admin=True,
        config={},
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
        hass.data.pop(DOMAIN, None)
    return unloaded
