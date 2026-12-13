"""Sensoren mit den Ergebnissen des Abgleichs."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPower, UnitOfTemperature, UnitOfVolumeFlowRate
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_UPDATED, VERSION

SYSTEM_KEYS = ("heizlast_gesamt", "durchfluss_gesamt", "vorlauf_min", "kritischer_raum")


def _keys(results: dict[str, Any]) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = [("sys", k) for k in SYSTEM_KEYS]
    for room in results.get("rooms", []):
        if room.get("id"):
            keys.append(("raum", room["id"]))
        for rad in room.get("heizkoerper", []):
            if rad.get("id"):
                keys.append(("hk", rad["id"]))
        for circ in room.get("fbh_kreise", []):
            if circ.get("id"):
                keys.append(("fbh", circ["id"]))
    return keys


def _find(results: dict[str, Any], kind: str, item_id: str) -> tuple[dict | None, dict | None]:
    for room in results.get("rooms", []):
        if kind == "raum" and room.get("id") == item_id:
            return room, room
        list_key = "heizkoerper" if kind == "hk" else "fbh_kreise"
        if kind in ("hk", "fbh"):
            for item in room.get(list_key, []):
                if item.get("id") == item_id:
                    return room, item
    return None, None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    mgr = hass.data[DOMAIN]
    device = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Hydraulikabgleich",
        manufacturer="Hydraulikabgleich",
        model="Berechnung",
        sw_version=VERSION,
        entry_type=DeviceEntryType.SERVICE,
    )
    known: dict[tuple[str, str], AbgleichSensor] = {}

    @callback
    def _sync() -> None:
        wanted = _keys(mgr.results)
        new = [AbgleichSensor(mgr, entry, device, kind, item_id) for kind, item_id in wanted if (kind, item_id) not in known]
        for ent in new:
            known[(ent.kind, ent.item_id)] = ent
        if new:
            async_add_entities(new)
        registry = er.async_get(hass)
        for key in [k for k in known if k not in wanted]:
            ent = known.pop(key)
            if ent.entity_id and registry.async_get(ent.entity_id):
                registry.async_remove(ent.entity_id)

    _sync()
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_UPDATED, _sync))


class AbgleichSensor(SensorEntity):
    """Ein Ergebniswert."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, mgr, entry: ConfigEntry, device: DeviceInfo, kind: str, item_id: str) -> None:
        self.mgr = mgr
        self.kind = kind
        self.item_id = item_id
        self._attr_unique_id = f"{entry.entry_id}_{kind}_{item_id}"
        self._attr_device_info = device
        if kind == "sys":
            self._setup_system(item_id)
        elif kind == "raum":
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_native_unit_of_measurement = UnitOfPower.WATT
            self._attr_icon = "mdi:home-thermometer"
        elif kind == "hk":
            self._attr_icon = "mdi:radiator"
        elif kind == "fbh":
            self._attr_device_class = SensorDeviceClass.VOLUME_FLOW_RATE
            self._attr_native_unit_of_measurement = UnitOfVolumeFlowRate.LITERS_PER_MINUTE
            self._attr_icon = "mdi:heating-coil"
            self._attr_suggested_display_precision = 2

    def _setup_system(self, key: str) -> None:
        if key == "heizlast_gesamt":
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_native_unit_of_measurement = UnitOfPower.WATT
        elif key == "durchfluss_gesamt":
            self._attr_device_class = SensorDeviceClass.VOLUME_FLOW_RATE
            self._attr_native_unit_of_measurement = UnitOfVolumeFlowRate.LITERS_PER_MINUTE
            self._attr_suggested_display_precision = 1
        elif key == "vorlauf_min":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_suggested_display_precision = 1
        else:
            self._attr_icon = "mdi:home-alert"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self.async_write_ha_state))

    @property
    def name(self) -> str:
        if self.kind == "sys":
            return {
                "heizlast_gesamt": "Heizlast gesamt",
                "durchfluss_gesamt": "Durchfluss gesamt",
                "vorlauf_min": "Benötigte Vorlauftemperatur",
                "kritischer_raum": "Kritischer Raum",
            }[self.item_id]
        room, item = _find(self.mgr.results, self.kind, self.item_id)
        room_name = (room or {}).get("name", "Raum")
        if self.kind == "raum":
            return f"{room_name} Heizlast"
        if self.kind == "hk":
            return f"{room_name} {(item or {}).get('name', 'Heizkörper')} Voreinstellung"
        return f"{room_name} {(item or {}).get('name', 'Kreis')} Durchfluss"

    @property
    def available(self) -> bool:
        if self.kind == "sys":
            return True
        return _find(self.mgr.results, self.kind, self.item_id)[1] is not None

    @property
    def native_value(self) -> Any:
        res = self.mgr.results
        if self.kind == "sys":
            system = res.get("system", {})
            if self.item_id == "heizlast_gesamt":
                return system.get("heizlast_gesamt")
            if self.item_id == "durchfluss_gesamt":
                flow = system.get("durchfluss_gesamt_lh")
                return round(flow / 60.0, 2) if flow is not None else None
            if self.item_id == "vorlauf_min":
                return system.get("vorlauf_min")
            return system.get("kritischer_raum") or "–"
        _, item = _find(res, self.kind, self.item_id)
        if item is None:
            return None
        if self.kind == "raum":
            return item["heizlast"]["heizlast"]
        if self.kind == "hk":
            return item.get("einstellung") or "–"
        return item.get("durchfluss_lmin")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.kind == "sys":
            if self.item_id == "kritischer_raum":
                return {"hinweise": self.mgr.results.get("system", {}).get("hinweise", [])}
            return None
        room, item = _find(self.mgr.results, self.kind, self.item_id)
        if item is None:
            return None
        if self.kind == "raum":
            return {
                "transmission_w": item["heizlast"]["transmission"],
                "lueftung_w": item["heizlast"]["lueftung"],
                "fussbodenheizung_w": item.get("fbh_leistung"),
                "heizkoerper_w": item.get("hk_leistung"),
                "hinweise": item.get("hinweise", []),
            }
        if self.kind == "hk":
            keys = (
                "ventil",
                "einstellung_aktuell",
                "durchfluss_lh",
                "durchfluss_aktuell_lh",
                "kv_soll",
                "leistung_nenn",
                "leistung_soll",
                "ruecklauf",
                "spreizung",
                "vorlauf_benoetigt",
                "unterdimensioniert",
                "erledigt",
                "hinweise",
            )
            return {k: item.get(k) for k in keys} | {"raum": room.get("name") if room else None}
        return {
            "einstellung": item.get("einstellung"),
            "durchfluss_lh": item.get("durchfluss_lh"),
            "leistung_w": item.get("leistung"),
            "laenge_m": item.get("laenge"),
            "laenge_geschaetzt": item.get("laenge_geschaetzt"),
            "raum": room.get("name") if room else None,
        }
