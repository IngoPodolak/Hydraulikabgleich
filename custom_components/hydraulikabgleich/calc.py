"""Rechenkern für den hydraulischen Abgleich.

Reines Python ohne Home-Assistant-Abhängigkeiten, damit er sich einzeln testen lässt.
Alle Leistungen in W, Temperaturen in °C, Durchflüsse in l/h.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).parent / "data"
WATER_FACTOR = 1.163  # Wh/(kg·K), 1 l Wasser ≈ 1 kg
AIR_FACTOR = 0.34  # Wh/(m³·K)
NORM_DT_LOG = (75 - 65) / math.log((75 - 20) / (65 - 20))  # ≈ 49,83 K
MIN_FLOW = 5.0  # l/h


@dataclass
class Databases:
    """Geladene Stammdaten."""

    valves: dict[str, Any]
    building: dict[str, Any]
    radiators: dict[str, Any]

    @classmethod
    def load(cls, data_dir: Path = DATA_DIR) -> "Databases":
        def _read(name: str) -> dict[str, Any]:
            return json.loads((data_dir / name).read_text(encoding="utf-8"))

        return cls(_read("valves.json"), _read("building.json"), _read("radiators.json"))

    def valve(self, family_id: str | None) -> dict[str, Any] | None:
        for fam in self.valves["families"]:
            if fam["id"] == family_id:
                return fam
        return None

    def building_class(self, class_id: str | None) -> dict[str, Any]:
        classes = self.building["classes"]
        for cls_ in classes:
            if cls_["id"] == class_id:
                return cls_
        return classes[2]


DEFAULT_PROJECT: dict[str, Any] = {
    "version": 1,
    "building": {
        "baujahr_klasse": "1969_1978",
        "norm_aussentemp": -12,
        "lueftung": "fenster",
        "dp_ventil_mbar": 100,
        "anbindung_m": 4,
    },
    "system": {
        "vorlauf": 55,
        "ruecklauf": 45,
        "fbh_vorlauf": 35,
        "fbh_spreizung": 5,
    },
    "rooms": [],
}


# --------------------------------------------------------------------------- helpers


def _num(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def dt_log(t_flow: float, t_return: float, t_room: float) -> float:
    """Logarithmische Übertemperatur."""
    a = t_flow - t_room
    b = t_return - t_room
    if a <= 0 or b <= 0:
        return 0.0
    if abs(a - b) < 1e-6:
        return a
    return (a - b) / math.log(a / b)


def radiator_power(phi_n: float, n: float, t_flow: float, t_return: float, t_room: float) -> float:
    """Leistung eines Heizkörpers bei beliebigen Systemtemperaturen."""
    dtl = dt_log(t_flow, t_return, t_room)
    if dtl <= 0:
        return 0.0
    return phi_n * (dtl / NORM_DT_LOG) ** n


def _interp_height(table: dict[str, float], height: float) -> float | None:
    points = sorted((float(h), float(w)) for h, w in table.items())
    if not points:
        return None
    if len(points) == 1:
        return points[0][1] * height / points[0][0]
    if height <= points[0][0]:
        (h1, w1), (h2, w2) = points[0], points[1]
    elif height >= points[-1][0]:
        (h1, w1), (h2, w2) = points[-2], points[-1]
    else:
        for (h1, w1), (h2, w2) in zip(points, points[1:]):
            if h1 <= height <= h2:
                break
    value = w1 + (w2 - w1) * (height - h1) / (h2 - h1)
    return max(value, 0.0)


def nominal_power(db: Databases, radiator: dict[str, Any]) -> tuple[float | None, str]:
    """Normleistung bei 75/65/20 °C. Liefert (Wert, Quelle)."""
    manual = _num(radiator.get("leistung_nenn"))
    if manual and manual > 0:
        return manual, "Typenschild"
    rtype = str(radiator.get("bauart", ""))
    table = db.radiators["types"].get(rtype)
    height = _num(radiator.get("hoehe"))
    length = _num(radiator.get("laenge"))
    if table and height and length:
        per_m = _interp_height(table, height)
        if per_m:
            return per_m * length / 1000.0, "Datenbank"
    return None, "fehlt"


def _round_up(value: float, step: float) -> float:
    return math.ceil(value / step - 1e-9) * step


def _fmt_stage(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.1f}".replace(".", ",")


def _stage_value(label: str) -> float | None:
    try:
        return float(str(label).replace(",", "."))
    except ValueError:
        return None


def kv_for_setting(family: dict[str, Any], setting: Any) -> float | None:
    """kv-Wert einer eingestellten Stufe (interpoliert)."""
    if family.get("kind") != "kv" or setting in (None, ""):
        return None
    label = str(setting).strip().upper()
    stages = family["stages"]
    kvs = family["kv"]
    if label in stages:
        return kvs[stages.index(label)]
    value = _stage_value(label)
    if value is None:
        return None
    numeric = [(v, kv) for v, kv in ((_stage_value(s), k) for s, k in zip(stages, kvs)) if v is not None]
    numeric.sort()
    if not numeric:
        return None
    if value <= numeric[0][0]:
        return numeric[0][1]
    if value >= numeric[-1][0]:
        return numeric[-1][1]
    for (v1, k1), (v2, k2) in zip(numeric, numeric[1:]):
        if v1 <= value <= v2:
            return k1 + (k2 - k1) * (value - v1) / (v2 - v1)
    return None


def select_valve_setting(family: dict[str, Any] | None, flow_lh: float, dp_bar: float) -> dict[str, Any]:
    """Empfohlene Ventileinstellung für einen Soll-Durchfluss."""
    result: dict[str, Any] = {"setting": None, "kv_req": None, "note": None}
    if family is None:
        result["note"] = "Kein Ventil gewählt"
        return result
    kind = family.get("kind")
    if kind == "none":
        result["setting"] = "–"
        result["note"] = family.get("hint") or "Ventil ohne Voreinstellung"
        return result

    if kind == "kv":
        kv_req = (flow_lh / 1000.0) / math.sqrt(dp_bar)
        result["kv_req"] = round(kv_req, 3)
        stages = family["stages"]
        kvs = family["kv"]
        step = float(family.get("step", 1))
        numeric = [(v, kv) for v, kv in ((_stage_value(s), k) for s, k in zip(stages, kvs)) if v is not None]
        numeric.sort()
        if not numeric:
            return result
        if kv_req <= numeric[0][1]:
            result["setting"] = _fmt_stage(numeric[0][0])
            if kv_req < numeric[0][1] * 0.8:
                result["note"] = "Kleinste Stufe – Durchfluss etwas höher als nötig"
            return result
        if kv_req > numeric[-1][1]:
            if "N" in stages:
                result["setting"] = "N"
                if kv_req > kvs[stages.index("N")]:
                    result["note"] = "Ventil voll offen reicht nicht ganz – Heizkurve oder Heizkörper prüfen"
            else:
                result["setting"] = _fmt_stage(numeric[-1][0])
                result["note"] = "Größte Stufe reicht nicht ganz – Heizkurve oder Heizkörper prüfen"
            return result
        for (v1, k1), (v2, k2) in zip(numeric, numeric[1:]):
            if k1 <= kv_req <= k2:
                exact = v1 + (v2 - v1) * (kv_req - k1) / (k2 - k1) if k2 > k1 else v2
                value = min(_round_up(exact, step), numeric[-1][0])
                result["setting"] = _fmt_stage(value)
                return result
        return result

    if kind == "flow_stages":
        for label, flow in zip(family["stages"], family["flow"]):
            if flow >= flow_lh:
                result["setting"] = label
                return result
        result["setting"] = family["stages"][-1]
        result["note"] = "Größte Stufe reicht nicht ganz"
        return result

    if kind == "flow_direct":
        lo, hi = float(family["min"]), float(family["max"])
        res = float(family.get("resolution", 5))
        target = min(max(_round_up(flow_lh, res), lo), hi)
        divisor = float(family.get("divisor", 1))
        scale = target / divisor
        result["setting"] = _fmt_stage(round(scale * 2) / 2) if divisor != 1 else f"{int(target)} l/h"
        if flow_lh > hi:
            result["note"] = "Ventilbereich überschritten"
        return result

    return result


def _solve(func, lo: float, hi: float, target: float, iterations: int = 60) -> float:
    """Bisektion für eine monoton steigende Funktion."""
    for _ in range(iterations):
        mid = (lo + hi) / 2
        if func(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# --------------------------------------------------------------------------- Raumheizlast


def room_heat_load(db: Databases, project: dict[str, Any], room: dict[str, Any]) -> dict[str, Any]:
    building = project.get("building", {})
    bclass = db.building_class(building.get("baujahr_klasse"))
    t_e = _num(building.get("norm_aussentemp"), -12.0)
    t_i = _num(room.get("temperatur"), 20.0)
    dt = t_i - t_e
    adjacent = {a["id"]: a for a in db.building["adjacent"]}

    elements = room.get("bauteile", []) or []
    wall_out = sum(_num(e.get("flaeche"), 0) for e in elements if e.get("typ") == "aussenwand" and e.get("angrenzend", "aussen") == "aussen")
    openings_out = sum(
        _num(e.get("flaeche"), 0) for e in elements if e.get("typ") in ("fenster", "tuer") and e.get("angrenzend", "aussen") == "aussen"
    )
    wall_net_factor = max(wall_out - openings_out, 0) / wall_out if wall_out > 0 else 1.0

    transmission = 0.0
    area_outside = 0.0
    parts = []
    for elem in elements:
        area = _num(elem.get("flaeche"), 0.0) or 0.0
        if area <= 0:
            continue
        etype = elem.get("typ", "aussenwand")
        adj_id = elem.get("angrenzend", "aussen")
        if etype == "aussenwand" and adj_id == "aussen":
            area *= wall_net_factor
        u = _num(elem.get("u"))
        if u is None:
            u = bclass["u"].get(etype, 1.0)
        adj = adjacent.get(adj_id, adjacent["aussen"])
        if adj_id == "beheizt":
            t_adj = _num(elem.get("nachbar_temp"), t_i)
            b = (t_i - t_adj) / dt if dt else 0.0
        else:
            b = adj["b"]
        if adj_id == "aussen":
            area_outside += area
        loss = u * area * b * dt
        transmission += loss
        parts.append({"typ": etype, "flaeche": round(area, 2), "u": u, "b": round(b, 2), "verlust": round(loss)})

    wb = bclass.get("wb", 0.05) * area_outside * dt
    transmission += wb

    vent = {v["id"]: v for v in db.building["ventilation"]}
    n = _num(room.get("luftwechsel"))
    if n is None:
        n = vent.get(building.get("lueftung", "fenster"), vent["fenster"])["n"]
    volume = (_num(room.get("flaeche"), 0) or 0) * (_num(room.get("hoehe"), 2.5) or 2.5)
    ventilation = AIR_FACTOR * n * volume * dt

    total = max(transmission + ventilation, 0.0)
    manual = _num(room.get("heizlast_manuell"))
    return {
        "transmission": round(transmission),
        "waermebruecken": round(wb),
        "lueftung": round(ventilation),
        "berechnet": round(total),
        "heizlast": round(manual if manual is not None and manual > 0 else total),
        "manuell": manual is not None and manual > 0,
        "bauteile": parts,
    }


# --------------------------------------------------------------------------- Fußbodenheizung


def floor_capacity(db: Databases, project: dict[str, Any], room: dict[str, Any], circuit: dict[str, Any]) -> float:
    system = project.get("system", {})
    t_v = _num(system.get("fbh_vorlauf"), 35.0)
    spread = _num(system.get("fbh_spreizung"), 5.0)
    t_i = _num(room.get("temperatur"), 20.0)
    spacing = str(int(_num(circuit.get("verlegeabstand"), 15)))
    k = db.building["floor_k"].get(spacing, 5.9)
    cover = {c["id"]: c["f"] for c in db.building["floor_covering"]}.get(circuit.get("belag", "fliese"), 1.0)
    q = k * cover * dt_log(t_v, t_v - spread, t_i)
    q = min(q, db.building.get("floor_q_max", 100))
    return q * (_num(circuit.get("flaeche"), 0) or 0)


# --------------------------------------------------------------------------- Gesamtrechnung


def calculate(db: Databases, project: dict[str, Any]) -> dict[str, Any]:
    building = project.get("building", {})
    system = project.get("system", {})
    t_v = _num(system.get("vorlauf"), 55.0)
    t_r = _num(system.get("ruecklauf"), 45.0)
    spread = max(t_v - t_r, 1.0)
    fbh_spread = _num(system.get("fbh_spreizung"), 5.0) or 5.0
    dp_bar = max((_num(building.get("dp_ventil_mbar"), 100.0) or 100.0) / 1000.0, 0.005)
    anbindung = _num(building.get("anbindung_m"), 4.0) or 0.0

    rooms_out = []
    total_load = 0.0
    total_flow = 0.0
    vl_needed_max = 0.0
    critical_room = None
    system_warnings: list[str] = []

    for room in project.get("rooms", []) or []:
        t_i = _num(room.get("temperatur"), 20.0)
        load = room_heat_load(db, project, room)
        phi = float(load["heizlast"])
        total_load += phi
        warnings: list[str] = []

        # Fußbodenheizung zuerst
        circuits = room.get("fbh_kreise", []) or []
        caps = [floor_capacity(db, project, room, c) for c in circuits]
        fbh_cap = sum(caps)
        share = _num(room.get("fbh_anteil"))
        if circuits:
            fbh_phi = phi * share / 100.0 if share is not None else min(phi, fbh_cap)
            if fbh_phi > fbh_cap * 1.001:
                warnings.append("Fußbodenheizung schafft den vorgegebenen Anteil nicht")
        else:
            fbh_phi = 0.0

        circuits_out = []
        weights = []
        for c, cap in zip(circuits, caps):
            length = _num(c.get("laenge"))
            weights.append(length if length else cap)
        weight_sum = sum(weights) or 1.0
        for c, cap, w in zip(circuits, caps, weights):
            c_phi = fbh_phi * w / weight_sum
            flow = max(c_phi / (WATER_FACTOR * fbh_spread), MIN_FLOW) if c_phi > 0 else 0.0
            length = _num(c.get("laenge"))
            spacing = (_num(c.get("verlegeabstand"), 15) or 15) / 100.0
            est_length = (_num(c.get("flaeche"), 0) or 0) / spacing + 2 * anbindung
            dist = c.get("verteiler", "anzeiger")
            if dist == "dynacon":
                setting = f"{int(_round_up(flow, 5))} l/h"
            elif dist == "anzeiger":
                setting = f"{_round_up(flow / 60.0, 0.05):.2f}".replace(".", ",") + " l/min"
            else:
                setting = f"{flow:.0f} l/h"
            if length and length > 120:
                warnings.append(f"Kreis {c.get('name') or ''} ist länger als 120 m – Druckverlust prüfen")
            circuits_out.append(
                {
                    "id": c.get("id"),
                    "name": c.get("name") or "Kreis",
                    "kapazitaet": round(cap),
                    "leistung": round(c_phi),
                    "durchfluss_lh": round(flow, 1),
                    "durchfluss_lmin": round(flow / 60.0, 2),
                    "laenge": round(length if length else est_length, 1),
                    "laenge_geschaetzt": not bool(length),
                    "einstellung": setting,
                }
            )
            total_flow += flow

        # Heizkörper
        radiators = room.get("heizkoerper", []) or []
        hk_phi = max(phi - fbh_phi, 0.0)
        if circuits and not radiators and phi - fbh_phi > 1:
            warnings.append(f"Fußbodenheizung deckt nur {round(fbh_phi)} von {round(phi)} W")

        rad_data = []
        for rad in radiators:
            phi_n, source = nominal_power(db, rad)
            n = _num(rad.get("exponent"), db.radiators.get("exponent", 1.3)) or 1.3
            avail = radiator_power(phi_n, n, t_v, t_r, t_i) if phi_n else 0.0
            rad_data.append((rad, phi_n, source, n, avail))
        avail_sum = sum(d[4] for d in rad_data)

        rads_out = []
        for rad, phi_n, source, n, avail in rad_data:
            family = db.valve(rad.get("ventil"))
            out: dict[str, Any] = {
                "id": rad.get("id"),
                "name": rad.get("name") or "Heizkörper",
                "leistung_nenn": round(phi_n) if phi_n else None,
                "leistung_quelle": source,
                "ventil": family["name"] if family else None,
                "einstellung_aktuell": rad.get("einstellung_aktuell") or None,
                "hinweise": [],
            }
            if not phi_n:
                out["hinweise"].append("Leistung unbekannt – Bauart, Höhe und Länge oder Nennleistung angeben")
                rads_out.append(out)
                continue
            target = hk_phi * avail / avail_sum if avail_sum > 0 else 0.0
            out["leistung_soll"] = round(target)
            out["leistung_auslegung"] = round(avail)

            if target <= 0:
                out["durchfluss_lh"] = 0
                out["einstellung"] = "zu"
                rads_out.append(out)
                continue

            def power_at_return(tr: float, phi_n=phi_n, n=n) -> float:
                return radiator_power(phi_n, n, t_v, tr, t_i)

            undersized = target > avail * 1.001
            if undersized:
                t_ret = t_r
                flow = target / (WATER_FACTOR * spread)
            else:
                lo = t_i + 1.0
                if power_at_return(lo) >= target:
                    t_ret = lo
                else:
                    t_ret = _solve(power_at_return, lo, t_r, target)
                flow = target / (WATER_FACTOR * max(t_v - t_ret, 0.5))
            flow = max(flow, MIN_FLOW)

            # benötigter Vorlauf bei Auslegungsspreizung
            def power_at_flow(tv: float, phi_n=phi_n, n=n) -> float:
                return radiator_power(phi_n, n, tv, tv - spread, t_i)

            vl_needed = _solve(power_at_flow, t_i + spread + 0.5, 95.0, target)
            if vl_needed > vl_needed_max:
                vl_needed_max = vl_needed
                critical_room = room.get("name")

            valve = select_valve_setting(family, flow, dp_bar)
            if valve["note"]:
                out["hinweise"].append(valve["note"])
            if family and not family.get("verified", True) and family.get("hint"):
                out["hinweise"].append(family["hint"])
            if undersized:
                out["hinweise"].append(
                    f"Heizkörper zu klein für {round(t_v)} °C Vorlauf (deckt {round(avail)} von {round(target)} W)"
                )

            current_flow = None
            kv_cur = kv_for_setting(family, rad.get("einstellung_aktuell")) if family else None
            if kv_cur is not None:
                current_flow = kv_cur * math.sqrt(dp_bar) * 1000.0

            out.update(
                {
                    "ruecklauf": round(t_ret, 1),
                    "spreizung": round(t_v - t_ret, 1),
                    "durchfluss_lh": round(flow, 1),
                    "kv_soll": valve["kv_req"],
                    "einstellung": valve["setting"],
                    "durchfluss_aktuell_lh": round(current_flow, 1) if current_flow is not None else None,
                    "unterdimensioniert": undersized,
                    "vorlauf_benoetigt": round(vl_needed, 1),
                    "erledigt": bool(rad.get("erledigt")),
                }
            )
            total_flow += flow
            rads_out.append(out)

        if not radiators and not circuits and phi > 0:
            warnings.append("Keine Heizfläche erfasst")

        rooms_out.append(
            {
                "id": room.get("id"),
                "name": room.get("name") or "Raum",
                "temperatur": t_i,
                "heizlast": load,
                "fbh_leistung": round(fbh_phi),
                "fbh_kapazitaet": round(fbh_cap),
                "hk_leistung": round(hk_phi),
                "heizkoerper": rads_out,
                "fbh_kreise": circuits_out,
                "hinweise": warnings,
            }
        )

    if vl_needed_max and vl_needed_max > t_v + 0.5:
        system_warnings.append(
            f"Für {critical_room} reichen {round(t_v)} °C Vorlauf nicht – nötig sind etwa {round(vl_needed_max)} °C"
        )

    return {
        "rooms": rooms_out,
        "system": {
            "heizlast_gesamt": round(total_load),
            "durchfluss_gesamt_lh": round(total_flow, 1),
            "vorlauf_min": round(vl_needed_max, 1) if vl_needed_max else None,
            "kritischer_raum": critical_room,
            "vorlauf": t_v,
            "ruecklauf": t_r,
            "hinweise": system_warnings,
        },
    }
