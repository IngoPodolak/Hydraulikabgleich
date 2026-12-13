"""Integrationstest in einer echten Home-Assistant-Testumgebung."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

DOMAIN = "hydraulikabgleich"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


PROJECT = {
    "building": {"baujahr_klasse": "1969_1978", "norm_aussentemp": -12, "lueftung": "fenster"},
    "system": {"vorlauf": 55, "ruecklauf": 45},
    "rooms": [
        {
            "id": "r1",
            "name": "Wohnen",
            "flaeche": 25,
            "hoehe": 2.5,
            "temperatur": 20,
            "bauteile": [{"id": "b1", "typ": "aussenwand", "angrenzend": "aussen", "flaeche": 15}],
            "heizkoerper": [
                {"id": "h1", "name": "Fenster", "bauart": "22", "hoehe": 600, "laenge": 1400, "ventil": "heimeier_vexact2"}
            ],
            "fbh_kreise": [],
        }
    ],
}


async def test_setup_ws_and_sensors(hass: HomeAssistant, hass_ws_client) -> None:
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert "hydraulikabgleich" in hass.data["frontend_panels"]
    assert hass.states.get("sensor.hydraulikabgleich_heizlast_gesamt").state == "0"

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/get"})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["db"]["valves"]["families"]

    await client.send_json({"id": 2, "type": f"{DOMAIN}/save", "project": PROJECT})
    msg = await client.receive_json()
    assert msg["success"], msg
    await hass.async_block_till_done()

    total = hass.states.get("sensor.hydraulikabgleich_heizlast_gesamt")
    assert int(total.state) > 500
    hk = [s for s in hass.states.async_all("sensor") if s.entity_id.endswith("voreinstellung")]
    assert len(hk) == 1 and hk[0].state not in ("unknown", "unavailable", "–")
    room = hass.states.get("sensor.hydraulikabgleich_wohnen_heizlast")
    assert room is not None and int(room.state) == int(total.state)

    # Raum entfernen -> Sensoren verschwinden
    await client.send_json({"id": 3, "type": f"{DOMAIN}/save", "project": {**PROJECT, "rooms": []}})
    msg = await client.receive_json()
    assert msg["success"]
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hydraulikabgleich_wohnen_heizlast") is None

    await hass.services.async_call(DOMAIN, "berechnen", {}, blocking=True)

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "hydraulikabgleich" not in hass.data["frontend_panels"]
