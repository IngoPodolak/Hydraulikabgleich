"""Tests für den Rechenkern (ohne Home Assistant)."""

import importlib.util
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "hydraulikabgleich"
spec = importlib.util.spec_from_file_location("ha_calc", ROOT / "calc.py")
calc = importlib.util.module_from_spec(spec)
sys.modules["ha_calc"] = calc
spec.loader.exec_module(calc)

DB = calc.Databases.load(ROOT / "data")


def test_norm_power_matches_reference():
    assert math.isclose(calc.radiator_power(1000, 1.3, 75, 65, 20), 1000, rel_tol=1e-6)


def test_power_drops_at_low_temperature():
    p = calc.radiator_power(1000, 1.3, 55, 45, 20)
    assert 505 < p < 515  # ca. 51 % der Normleistung


def test_nominal_power_from_db():
    p, src = calc.nominal_power(DB, {"bauart": "22", "hoehe": 600, "laenge": 1000})
    assert src == "Datenbank" and math.isclose(p, 1679)
    p, _ = calc.nominal_power(DB, {"bauart": "22", "hoehe": 550, "laenge": 1000})
    assert 1452 < p < 1679


def test_valve_selection_vexact2():
    fam = DB.valve("heimeier_vexact2")
    # 100 l/h bei 50 mbar -> kv 0,447 -> mehr als Stufe 8 (0,343)
    res = calc.select_valve_setting(fam, 100, 0.05)
    assert res["setting"] == "8" and res["note"]
    # 30 l/h bei 50 mbar -> kv 0,134 -> knapp über Stufe 3 (0,130) -> 3,5
    res = calc.select_valve_setting(fam, 30, 0.05)
    assert res["setting"] == "3,5"


def test_valve_selection_flow_types():
    assert calc.select_valve_setting(DB.valve("danfoss_radv"), 40, 0.05)["setting"] == "5"
    assert calc.select_valve_setting(DB.valve("oventrop_aq"), 87, 0.05)["setting"] == "9"
    assert calc.select_valve_setting(DB.valve("heimeier_eclipse"), 87, 0.05)["setting"] == "90 l/h"


def test_kv_for_setting_interpolates():
    fam = DB.valve("danfoss_ran")
    assert calc.kv_for_setting(fam, "N") == 0.73
    assert math.isclose(calc.kv_for_setting(fam, "3,5"), (0.16 + 0.25) / 2)


def _project():
    p = {k: (v.copy() if isinstance(v, dict) else v) for k, v in calc.DEFAULT_PROJECT.items()}
    p["rooms"] = [
        {
            "id": "r1",
            "name": "Wohnen",
            "flaeche": 25,
            "hoehe": 2.5,
            "temperatur": 20,
            "bauteile": [
                {"typ": "aussenwand", "angrenzend": "aussen", "flaeche": 20},
                {"typ": "fenster", "angrenzend": "aussen", "flaeche": 4},
                {"typ": "boden", "angrenzend": "keller", "flaeche": 25},
            ],
            "heizkoerper": [
                {"id": "h1", "name": "Fenster", "bauart": "22", "hoehe": 600, "laenge": 1400, "ventil": "heimeier_vexact2", "einstellung_aktuell": "4"}
            ],
        },
        {
            "id": "r2",
            "name": "Bad",
            "flaeche": 8,
            "hoehe": 2.5,
            "temperatur": 24,
            "bauteile": [{"typ": "aussenwand", "angrenzend": "aussen", "flaeche": 8}],
            "heizkoerper": [{"id": "h2", "bauart": "bad", "leistung_nenn": 500, "ventil": "generisch"}],
            "fbh_kreise": [{"id": "f1", "flaeche": 5, "verlegeabstand": 10, "belag": "fliese", "verteiler": "anzeiger"}],
        },
    ]
    return p


def test_full_calculation():
    res = calc.calculate(DB, _project())
    wohnen, bad = res["rooms"]
    assert 1000 < wohnen["heizlast"]["heizlast"] < 3000
    hk = wohnen["heizkoerper"][0]
    assert hk["einstellung"] and hk["durchfluss_lh"] > 0
    assert hk["durchfluss_aktuell_lh"] is not None
    assert bad["fbh_kreise"][0]["einstellung"].endswith("l/min")
    assert res["system"]["vorlauf_min"] is not None
    assert res["system"]["heizlast_gesamt"] == wohnen["heizlast"]["heizlast"] + bad["heizlast"]["heizlast"]


def test_empty_project():
    res = calc.calculate(DB, calc.DEFAULT_PROJECT)
    assert res["rooms"] == [] and res["system"]["heizlast_gesamt"] == 0
