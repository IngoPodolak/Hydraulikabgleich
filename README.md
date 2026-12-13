# Hydraulikabgleich für Home Assistant

Berechnet die Ventil-Voreinstellungen für Heizkörper und Fußbodenheizung – direkt in Home Assistant, mit eigenem Seitenpanel.

Version 0.1 enthält die Berechnung. Die Optimierung aus Messdaten (Raumtemperatur, Ventilstellung, Vor- und Rücklauf) folgt in Version 0.2.

## Funktionen

- Gebäude, Anlage, Räume, Bauteile, Heizkörper, Fußbodenkreise und Ventile im Seitenpanel erfassen
- Raumheizlast vereinfacht berechnen (Transmission, Wärmebrücken, Lüftung) mit Standard-U-Werten nach Baualtersklasse
- Heizkörperleistung bei den eigenen Systemtemperaturen, Rücklauftemperatur und Soll-Durchfluss je Heizkörper
- Ventilstufe aus der Ventil-Datenbank (Heimeier, Danfoss, Oventrop, Resideo/Honeywell, Herz, Kermi, Purmo, dynamische Ventile)
- Fußbodenheizung: Durchfluss je Kreis in l/min bzw. l/h, Kreislänge geschätzt, wenn unbekannt
- Benötigte Vorlauftemperatur und kritischer Raum (wichtig für Wärmepumpen)
- Einstellliste zum Abhaken beim Rundgang
- Sensoren für Heizlast, Voreinstellung und Durchfluss je Raum, Heizkörper und Kreis
- Export und Import des Projekts als JSON

## Installation

Über den Marketplace in Home Assistant oder als benutzerdefiniertes Repository:

```
https://github.com/IngoPodolak/Hydraulikabgleich
```

Danach Home Assistant neu starten und unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** „Hydraulikabgleich“ wählen. In der Seitenleiste erscheint das Panel **Hydraulikabgleich** (nur für Administratoren).

## Bedienung

1. **Gebäude & Anlage**: Baualtersklasse, Norm-Außentemperatur, Lüftung, Auslegungs-Vorlauf und -Rücklauf, Differenzdruck am Ventil (Standard 100 mbar).
2. **Räume**: jeden beheizten Raum anlegen – Fläche, Höhe, Wunschtemperatur, Außenflächen (Außenwand brutto, Fenster werden abgezogen), Heizkörper mit Ventil und aktueller Stufe, Fußbodenkreise.
3. **Einstellliste**: zeigt für jedes Ventil die empfohlene Stufe und den Soll-Durchfluss.
4. **Speichern** übernimmt das Projekt und aktualisiert die Sensoren.

Hinweis: Die Zahl am Thermostatkopf ist die Raumtemperatur, nicht die Voreinstellung. Die Voreinstellung sitzt am Ventilunterteil unter dem Kopf.

## Sensoren

| Sensor | Inhalt |
| --- | --- |
| Heizlast gesamt | Summe aller Räume (W) |
| Durchfluss gesamt | Summe aller Heizflächen (l/min) |
| Benötigte Vorlauftemperatur | Vorlauf, den der knappste Heizkörper bei Auslegungsspreizung braucht |
| Kritischer Raum | Raum mit dem höchsten Vorlaufbedarf |
| `<Raum>` Heizlast | Raumheizlast (W), Attribute mit Aufteilung |
| `<Raum> <Heizkörper>` Voreinstellung | Empfohlene Stufe, Attribute mit Durchfluss, kv, Rücklauf, Hinweisen |
| `<Raum> <Kreis>` Durchfluss | Soll-Durchfluss des Fußbodenkreises (l/min) |

Dienst: `hydraulikabgleich.berechnen` rechnet das gespeicherte Projekt neu.

## Grenzen

- Vereinfachtes Verfahren mit Richtwerten. Kein Nachweis für BEG-Förderung oder GEG; dafür ist die Bestätigung eines Fachbetriebs nötig.
- Ventile mit dem Hinweis „Richtwerte“ in der Datenbank haben noch keine vollständige Herstellertabelle. Die Datenbank liegt unter `custom_components/hydraulikabgleich/data/valves.json` und lässt sich erweitern.
- Fußbodenheizung: Wärmeabgabe über Richtwerte je Verlegeabstand und Belag, ohne Druckverlustberechnung.

## Roadmap

- 0.2: Auswertung von Raumtemperatur, Ventilstellung sowie Vor- und Rücklauf aus Home Assistant, Empfehlungen, Rückmeldung „zu kalt / zu warm“, Zeitplan
- 0.3: Automatische Begrenzung der Ventilöffnung über smarte Thermostate und KNX, Abgleich der Heizlast mit gemessener Energie
- Neue Gestaltung des Panels im Stil der übrigen Dashboards

## Entwicklung

```
pip install pytest-homeassistant-custom-component home-assistant-frontend
pytest
```

## Lizenz

MIT
