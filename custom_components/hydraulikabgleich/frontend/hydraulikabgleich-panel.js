/* Hydraulikabgleich – Seitenpanel (Version 1, funktionale Oberfläche). */

const DOMAIN = "hydraulikabgleich";

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const uid = () => Math.random().toString(36).slice(2, 10);
const fmt = (v, d = 0) =>
  v === null || v === undefined || v === "" || Number.isNaN(Number(v))
    ? "–"
    : Number(v).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });

const RAD_TYPES = ["10", "11", "20", "21", "22", "33"];
const SPACINGS = ["10", "15", "20", "25", "30"];

class HydraulikabgleichPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "uebersicht";
    this._open = new Set();
    this._dirty = false;
    this._loaded = false;
    this._error = null;
    this._calcTimer = null;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._loaded && !this._loading) this._load();
    const mb = this.shadowRoot.querySelector("ha-menu-button");
    if (mb) mb.hass = hass;
  }

  set narrow(n) {
    this._narrow = n;
    const mb = this.shadowRoot.querySelector("ha-menu-button");
    if (mb) mb.narrow = n;
  }

  set panel(p) {
    this._panel = p;
  }

  connectedCallback() {
    if (!this._bound) {
      this.shadowRoot.addEventListener("change", (e) => this._onChange(e));
      this.shadowRoot.addEventListener("click", (e) => this._onClick(e));
      this._bound = true;
    }
    this._render();
  }

  async _load() {
    this._loading = true;
    try {
      const res = await this._hass.callWS({ type: `${DOMAIN}/get` });
      this._project = res.project;
      this._results = res.results;
      this._db = res.db;
      this._version = res.version;
      this._loaded = true;
      this._error = null;
    } catch (err) {
      this._error = err?.message || String(err);
    }
    this._loading = false;
    this._render();
  }

  // ------------------------------------------------------------------ data helpers

  _get(path) {
    return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), this._project);
  }

  _set(path, value) {
    const keys = path.split(".");
    let obj = this._project;
    for (let i = 0; i < keys.length - 1; i++) obj = obj[keys[i]];
    obj[keys[keys.length - 1]] = value;
  }

  _valve(id) {
    return this._db.valves.families.find((f) => f.id === id);
  }

  _roomResult(id) {
    return (this._results?.rooms || []).find((r) => r.id === id);
  }

  _markDirty() {
    this._dirty = true;
    const b = this.shadowRoot.querySelector(".dirty");
    if (b) b.hidden = false;
    clearTimeout(this._calcTimer);
    this._calcTimer = setTimeout(() => this._calculate(), 500);
  }

  async _calculate() {
    try {
      const res = await this._hass.callWS({ type: `${DOMAIN}/calculate`, project: this._project });
      this._results = res.results;
      this._updateResults();
    } catch (err) {
      this._toast(`Berechnung fehlgeschlagen: ${err?.message || err}`);
    }
  }

  async _save() {
    try {
      const res = await this._hass.callWS({ type: `${DOMAIN}/save`, project: this._project });
      this._project = res.project;
      this._results = res.results;
      this._dirty = false;
      this._render();
      this._toast("Gespeichert – Sensoren sind aktualisiert.");
    } catch (err) {
      this._toast(`Speichern fehlgeschlagen: ${err?.message || err}`);
    }
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  // ------------------------------------------------------------------ events

  _onChange(e) {
    const el = e.target;
    const path = el.dataset.path;
    if (path) {
      let value;
      if (el.type === "checkbox") value = el.checked;
      else if (el.dataset.type === "num") {
        const raw = el.value.replace(",", ".").trim();
        value = raw === "" ? null : Number(raw);
        if (value !== null && Number.isNaN(value)) value = null;
      } else value = el.value;
      this._set(path, value);
      this._markDirty();
      if (el.dataset.rerender !== undefined) this._render();
      return;
    }
    if (el.dataset.action === "import" && el.files?.length) this._import(el.files[0]);
  }

  _onClick(e) {
    const el = e.target.closest("[data-action]");
    if (!el || el.tagName === "INPUT") return;
    const a = el.dataset.action;
    const ri = el.dataset.room !== undefined ? Number(el.dataset.room) : null;
    const ii = el.dataset.item !== undefined ? Number(el.dataset.item) : null;
    const rooms = this._project?.rooms;
    switch (a) {
      case "tab":
        this._tab = el.dataset.tab;
        this._render();
        return;
      case "save":
        this._save();
        return;
      case "reload":
        this._loaded = false;
        this._load();
        return;
      case "toggle":
        this._open.has(el.dataset.id) ? this._open.delete(el.dataset.id) : this._open.add(el.dataset.id);
        this._render();
        return;
      case "add-room": {
        const id = uid();
        rooms.push({
          id,
          name: `Raum ${rooms.length + 1}`,
          flaeche: null,
          hoehe: 2.5,
          temperatur: 20,
          bauteile: [
            { id: uid(), typ: "aussenwand", angrenzend: "aussen", flaeche: null },
            { id: uid(), typ: "fenster", angrenzend: "aussen", flaeche: null },
          ],
          heizkoerper: [],
          fbh_kreise: [],
        });
        this._open.add(id);
        break;
      }
      case "copy-room": {
        const copy = JSON.parse(JSON.stringify(rooms[ri]));
        copy.id = uid();
        copy.name = `${copy.name} (Kopie)`;
        for (const k of ["bauteile", "heizkoerper", "fbh_kreise"]) (copy[k] || []).forEach((x) => (x.id = uid()));
        rooms.splice(ri + 1, 0, copy);
        this._open.add(copy.id);
        break;
      }
      case "del-room":
        if (!confirm(`Raum „${rooms[ri].name}“ löschen?`)) return;
        rooms.splice(ri, 1);
        break;
      case "add-elem":
        rooms[ri].bauteile.push({ id: uid(), typ: "aussenwand", angrenzend: "aussen", flaeche: null });
        break;
      case "del-elem":
        rooms[ri].bauteile.splice(ii, 1);
        break;
      case "add-hk":
        rooms[ri].heizkoerper.push({
          id: uid(),
          name: `HK ${rooms[ri].heizkoerper.length + 1}`,
          bauart: "22",
          hoehe: 600,
          laenge: 1000,
          ventil: "heimeier_vexact2",
          einstellung_aktuell: "",
        });
        break;
      case "del-hk":
        rooms[ri].heizkoerper.splice(ii, 1);
        break;
      case "add-fbh":
        (rooms[ri].fbh_kreise ||= []).push({
          id: uid(),
          name: `Kreis ${rooms[ri].fbh_kreise.length + 1}`,
          flaeche: rooms[ri].flaeche,
          verlegeabstand: 15,
          belag: "fliese",
          verteiler: "anzeiger",
        });
        break;
      case "del-fbh":
        rooms[ri].fbh_kreise.splice(ii, 1);
        break;
      case "export":
        this._export();
        return;
      default:
        return;
    }
    this._markDirty();
    this._render();
  }

  _export() {
    const blob = new Blob([JSON.stringify(this._project, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "hydraulikabgleich-projekt.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  async _import(file) {
    try {
      const data = JSON.parse(await file.text());
      if (!Array.isArray(data.rooms)) throw new Error("Keine Räume gefunden");
      this._project = data;
      this._markDirty();
      this._render();
      this._toast("Projekt importiert – zum Übernehmen speichern.");
    } catch (err) {
      this._toast(`Import fehlgeschlagen: ${err.message}`);
    }
  }

  // ------------------------------------------------------------------ field helpers

  _num(label, path, opts = {}) {
    const v = this._get(path);
    return `<label class="field ${opts.cls || ""}"><span>${esc(label)}</span>
      <div class="inp"><input inputmode="decimal" data-path="${path}" data-type="num"
        value="${v === null || v === undefined ? "" : esc(String(v).replace(".", ","))}"
        placeholder="${esc(opts.ph ?? "")}" ${opts.rerender ? "data-rerender" : ""}>${opts.unit ? `<em>${esc(opts.unit)}</em>` : ""}</div></label>`;
  }

  _text(label, path, opts = {}) {
    return `<label class="field ${opts.cls || ""}"><span>${esc(label)}</span>
      <div class="inp"><input data-path="${path}" value="${esc(this._get(path) ?? "")}" placeholder="${esc(opts.ph ?? "")}"
      ${opts.rerender ? "data-rerender" : ""}></div></label>`;
  }

  _select(label, path, options, opts = {}) {
    const cur = String(this._get(path) ?? "");
    const o = options
      .map(([v, t]) => `<option value="${esc(v)}" ${String(v) === cur ? "selected" : ""}>${esc(t)}</option>`)
      .join("");
    return `<label class="field ${opts.cls || ""}"><span>${esc(label)}</span>
      <div class="inp"><select data-path="${path}" ${opts.rerender ? "data-rerender" : ""}>${o}</select></div></label>`;
  }

  // ------------------------------------------------------------------ render

  _render() {
    const root = this.shadowRoot;
    let body;
    if (this._error) {
      body = `<div class="card error"><b>Fehler beim Laden:</b> ${esc(this._error)}
        <p><button data-action="reload">Erneut versuchen</button></p></div>`;
    } else if (!this._loaded) {
      body = `<div class="card">Lade …</div>`;
    } else {
      body = {
        uebersicht: () => this._renderOverview(),
        gebaeude: () => this._renderBuilding(),
        raeume: () => this._renderRooms(),
        liste: () => this._renderList(),
      }[this._tab]();
    }
    const tabs = [
      ["uebersicht", "Übersicht"],
      ["gebaeude", "Gebäude & Anlage"],
      ["raeume", "Räume"],
      ["liste", "Einstellliste"],
    ]
      .map(([id, t]) => `<button class="tab ${this._tab === id ? "on" : ""}" data-action="tab" data-tab="${id}">${t}</button>`)
      .join("");
    root.innerHTML = `<style>${STYLE}</style>
      <div class="top">
        <ha-menu-button></ha-menu-button>
        <h1>Hydraulikabgleich</h1>
        <span class="dirty" ${this._dirty ? "" : "hidden"}>nicht gespeichert</span>
        <button class="primary" data-action="save" ${this._loaded ? "" : "disabled"}>Speichern</button>
      </div>
      <nav>${tabs}</nav>
      <main>${body}</main>`;
    const mb = root.querySelector("ha-menu-button");
    if (mb) {
      mb.hass = this._hass;
      mb.narrow = this._narrow;
    }
  }

  _updateResults() {
    this.shadowRoot.querySelectorAll("[data-res]").forEach((el) => {
      const key = el.dataset.res;
      if (key === "overview") el.innerHTML = this._overviewInner();
      else if (key === "list") el.innerHTML = this._listInner();
      else if (key.startsWith("room:")) el.innerHTML = this._roomResultHtml(key.slice(5));
      else if (key.startsWith("hk:")) el.innerHTML = this._hkResultHtml(key.slice(3));
      else if (key.startsWith("fbh:")) el.innerHTML = this._fbhResultHtml(key.slice(4));
      else if (key.startsWith("head:")) el.innerHTML = this._roomHeadStats(key.slice(5));
    });
  }

  // Übersicht ---------------------------------------------------------

  _renderOverview() {
    return `<div data-res="overview">${this._overviewInner()}</div>`;
  }

  _overviewInner() {
    const s = this._results?.system || {};
    const rooms = this._results?.rooms || [];
    const vlWarn = s.vorlauf_min && s.vorlauf && s.vorlauf_min > s.vorlauf + 0.5;
    const tiles = `<div class="tiles">
      <div class="tile"><span>Heizlast gesamt</span><b>${fmt(s.heizlast_gesamt)} W</b></div>
      <div class="tile"><span>Durchfluss gesamt</span><b>${fmt(s.durchfluss_gesamt_lh)} l/h</b><small>${fmt((s.durchfluss_gesamt_lh || 0) / 60, 2)} l/min</small></div>
      <div class="tile ${vlWarn ? "warn" : ""}"><span>Benötigter Vorlauf</span><b>${fmt(s.vorlauf_min, 1)} °C</b><small>eingestellt: ${fmt(s.vorlauf)} °C</small></div>
      <div class="tile"><span>Kritischer Raum</span><b>${esc(s.kritischer_raum || "–")}</b></div>
    </div>`;
    const warn = (s.hinweise || []).map((h) => `<div class="note warn">${esc(h)}</div>`).join("");
    if (!rooms.length) {
      return `${tiles}<div class="card empty"><p>Noch keine Räume erfasst.</p>
        <p>1. Unter <b>Gebäude & Anlage</b> Baujahr, Norm-Außentemperatur und Systemtemperaturen prüfen.<br>
        2. Unter <b>Räume</b> jeden beheizten Raum mit Außenflächen, Heizkörpern und Ventilen anlegen.<br>
        3. Die <b>Einstellliste</b> zeigt dann die Voreinstellung für jedes Ventil.</p>
        <button class="primary" data-action="tab" data-tab="raeume">Ersten Raum anlegen</button></div>`;
    }
    const rows = rooms
      .map((r) => {
        const hk = r.heizkoerper.map((h) => `${esc(h.name)}: <b>${esc(h.einstellung ?? "–")}</b>`).join(", ");
        const fb = r.fbh_kreise.map((c) => `${esc(c.name)}: <b>${esc(c.einstellung)}</b>`).join(", ");
        const issues = [...r.hinweise, ...r.heizkoerper.flatMap((h) => (h.unterdimensioniert ? ["Heizkörper zu klein"] : []))];
        return `<tr><td>${esc(r.name)}</td><td class="r">${fmt(r.heizlast.heizlast)} W</td>
          <td>${[hk, fb].filter(Boolean).join("<br>") || "–"}</td>
          <td>${issues.length ? `<span class="badge warn">${esc(issues[0])}</span>` : `<span class="badge ok">ok</span>`}</td></tr>`;
      })
      .join("");
    return `${tiles}${warn}<div class="card"><h2>Räume</h2>
      <table><thead><tr><th>Raum</th><th class="r">Heizlast</th><th>Empfehlung</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table>
      <p class="hint">Richtwerte nach vereinfachtem Verfahren. Kein Nachweis für Förderanträge.</p></div>`;
  }

  // Gebäude -----------------------------------------------------------

  _renderBuilding() {
    const b = this._db.building;
    const classes = b.classes.map((c) => [c.id, c.name]);
    const vent = b.ventilation.map((v) => [v.id, `${v.name} (n = ${String(v.n).replace(".", ",")} 1/h)`]);
    return `<div class="card"><h2>Gebäude</h2><div class="grid">
        ${this._select("Baualtersklasse", "building.baujahr_klasse", classes)}
        ${this._num("Norm-Außentemperatur", "building.norm_aussentemp", { unit: "°C", ph: "-12" })}
        ${this._select("Lüftung", "building.lueftung", vent)}
      </div><p class="hint">Die Baualtersklasse liefert Standard-U-Werte. Sanierte Bauteile bekommen im Raum einen eigenen U-Wert.
      Die Norm-Außentemperatur steht in DIN/TS 12831-1 für deinen Ort (Rhein-Main etwa −12 °C).</p></div>
      <div class="card"><h2>Heizkörper-Kreis</h2><div class="grid">
        ${this._num("Auslegungs-Vorlauf", "system.vorlauf", { unit: "°C" })}
        ${this._num("Auslegungs-Rücklauf", "system.ruecklauf", { unit: "°C" })}
        ${this._num("Differenzdruck am Ventil", "building.dp_ventil_mbar", { unit: "mbar", ph: "100" })}
      </div><p class="hint">Vorlauf bei Norm-Außentemperatur, also der höchste Punkt deiner Heizkurve.
      Der Differenzdruck legt fest, wie stark die Ventile drosseln; 100 mbar ist der übliche Auslegungswert.</p></div>
      <div class="card"><h2>Fußbodenheizung</h2><div class="grid">
        ${this._num("Vorlauf", "system.fbh_vorlauf", { unit: "°C" })}
        ${this._num("Spreizung", "system.fbh_spreizung", { unit: "K" })}
        ${this._num("Anbindeleitung (einfach)", "building.anbindung_m", { unit: "m" })}
      </div></div>
      <div class="card"><h2>Projekt</h2>
        <p>Das Projekt wird in Home Assistant gespeichert. Für eine Sicherung oder zum Übertragen auf eine andere Instanz:</p>
        <div class="row"><button data-action="export">Exportieren (JSON)</button>
        <label class="btn">Importieren<input type="file" accept="application/json" data-action="import" hidden></label></div>
        <p class="hint">Version ${esc(this._version)}</p></div>`;
  }

  // Räume -------------------------------------------------------------

  _renderRooms() {
    const rooms = this._project.rooms;
    const cards = rooms.map((r, i) => this._roomCard(r, i)).join("");
    return `${cards || `<div class="card empty">Noch keine Räume.</div>`}
      <button class="primary wide" data-action="add-room">+ Raum hinzufügen</button>`;
  }

  _roomHeadStats(id) {
    const rr = this._roomResult(id);
    if (!rr) return "";
    const bad = rr.hinweise.length || rr.heizkoerper.some((h) => h.unterdimensioniert);
    return `<b>${fmt(rr.heizlast.heizlast)} W</b> <span class="badge ${bad ? "warn" : "ok"}">${bad ? "prüfen" : "ok"}</span>`;
  }

  _roomCard(r, i) {
    const open = this._open.has(r.id);
    const head = `<div class="roomhead" data-action="toggle" data-id="${r.id}">
        <span class="chev">${open ? "▾" : "▸"}</span><h2>${esc(r.name)}</h2>
        <span class="stats" data-res="head:${r.id}">${this._roomHeadStats(r.id)}</span></div>`;
    if (!open) return `<div class="card room">${head}</div>`;
    const p = `rooms.${i}`;
    const b = this._db.building;
    const typeOpts = b.element_types.map((t) => [t.id, t.name]);
    const adjOpts = b.adjacent.map((a) => [a.id, a.name]);
    const cls = b.classes.find((c) => c.id === this._project.building.baujahr_klasse) || b.classes[0];
    const vent = b.ventilation.find((v) => v.id === this._project.building.lueftung) || b.ventilation[0];

    const elems = (r.bauteile || [])
      .map((e, j) => {
        const ep = `${p}.bauteile.${j}`;
        return `<div class="line">
          ${this._select("Bauteil", `${ep}.typ`, typeOpts, { cls: "w2" })}
          ${this._select("grenzt an", `${ep}.angrenzend`, adjOpts, { cls: "w2", rerender: true })}
          ${this._num("Fläche", `${ep}.flaeche`, { unit: "m²" })}
          ${this._num("U-Wert", `${ep}.u`, { unit: "W/m²K", ph: String(cls.u[e.typ] ?? "").replace(".", ",") })}
          ${e.angrenzend === "beheizt" ? this._num("Nachbar", `${ep}.nachbar_temp`, { unit: "°C", ph: "20" }) : ""}
          <button class="icon" title="Entfernen" data-action="del-elem" data-room="${i}" data-item="${j}">✕</button></div>`;
      })
      .join("");

    const valveOpts = this._db.valves.families.map((f) => [f.id, f.name]);
    const radOpts = [
      ...RAD_TYPES.map((t) => [t, `Typ ${t} (Platte)`]),
      ...this._db.radiators.other_types.map((t) => [t.id, t.name]),
    ];
    const hks = (r.heizkoerper || [])
      .map((h, j) => {
        const hp = `${p}.heizkoerper.${j}`;
        const isPlate = RAD_TYPES.includes(String(h.bauart));
        const fam = this._valve(h.ventil);
        const curLabel = fam?.kind === "kv" ? `Stufe jetzt (${fam.stages[0]}–${fam.stages[fam.stages.length - 1]})` : "Einstellung jetzt";
        return `<div class="sub"><div class="line">
          ${this._text("Name", `${hp}.name`, { cls: "w2" })}
          ${this._select("Bauart", `${hp}.bauart`, radOpts, { cls: "w2", rerender: true })}
          ${isPlate ? this._num("Bauhöhe", `${hp}.hoehe`, { unit: "mm" }) : ""}
          ${isPlate ? this._num("Baulänge", `${hp}.laenge`, { unit: "mm" }) : ""}
          ${this._num(isPlate ? "Nennleistung (opt.)" : "Nennleistung 75/65/20", `${hp}.leistung_nenn`, { unit: "W", ph: isPlate ? "aus Tabelle" : "" })}
          ${this._num("Exponent n", `${hp}.exponent`, { ph: "1,3" })}
          <button class="icon" title="Entfernen" data-action="del-hk" data-room="${i}" data-item="${j}">✕</button></div>
          <div class="line">
          ${this._select("Ventil", `${hp}.ventil`, valveOpts, { cls: "w3", rerender: true })}
          ${this._text(curLabel, `${hp}.einstellung_aktuell`, { ph: fam?.kind === "kv" ? "z. B. 4" : "" })}
          </div>${fam?.hint ? `<p class="hint">${esc(fam.hint)}</p>` : ""}
          <div class="result" data-res="hk:${h.id}">${this._hkResultHtml(h.id)}</div></div>`;
      })
      .join("");

    const covOpts = b.floor_covering.map((c) => [c.id, c.name]);
    const distOpts = this._db.valves.distributors.map((d) => [d.id, d.name]);
    const fbs = (r.fbh_kreise || [])
      .map((c, j) => {
        const cp = `${p}.fbh_kreise.${j}`;
        return `<div class="sub"><div class="line">
          ${this._text("Name", `${cp}.name`, { cls: "w2" })}
          ${this._num("Fläche", `${cp}.flaeche`, { unit: "m²" })}
          ${this._select("Verlegeabstand", `${cp}.verlegeabstand`, SPACINGS.map((s) => [s, `${s} cm`]))}
          ${this._select("Belag", `${cp}.belag`, covOpts)}
          ${this._num("Kreislänge (opt.)", `${cp}.laenge`, { unit: "m" })}
          ${this._select("Verteiler", `${cp}.verteiler`, distOpts, { cls: "w3" })}
          <button class="icon" title="Entfernen" data-action="del-fbh" data-room="${i}" data-item="${j}">✕</button></div>
          <div class="result" data-res="fbh:${c.id}">${this._fbhResultHtml(c.id)}</div></div>`;
      })
      .join("");

    return `<div class="card room open">${head}
      <div class="grid">
        ${this._text("Name", `${p}.name`)}
        ${this._num("Fläche", `${p}.flaeche`, { unit: "m²" })}
        ${this._num("Raumhöhe", `${p}.hoehe`, { unit: "m" })}
        ${this._num("Wunschtemperatur", `${p}.temperatur`, { unit: "°C" })}
        ${this._num("Luftwechsel (opt.)", `${p}.luftwechsel`, { unit: "1/h", ph: String(vent.n).replace(".", ",") })}
        ${this._num("Heizlast manuell (opt.)", `${p}.heizlast_manuell`, { unit: "W" })}
        ${(r.fbh_kreise || []).length && (r.heizkoerper || []).length ? this._num("Anteil FBH (opt.)", `${p}.fbh_anteil`, { unit: "%" }) : ""}
      </div>
      <h3>Bauteile</h3><p class="hint">Außenwand brutto eingeben – Fenster und Türen werden abgezogen. U-Wert leer lassen = Standardwert der Baualtersklasse.</p>
      ${elems}<button class="add" data-action="add-elem" data-room="${i}">+ Bauteil</button>
      <h3>Heizkörper</h3>${hks}<button class="add" data-action="add-hk" data-room="${i}">+ Heizkörper</button>
      <h3>Fußbodenheizung</h3>${fbs}<button class="add" data-action="add-fbh" data-room="${i}">+ Heizkreis</button>
      <div class="result room" data-res="room:${r.id}">${this._roomResultHtml(r.id)}</div>
      <div class="row end"><button data-action="copy-room" data-room="${i}">Raum kopieren</button>
      <button class="danger" data-action="del-room" data-room="${i}">Raum löschen</button></div></div>`;
  }

  _roomResultHtml(id) {
    const rr = this._roomResult(id);
    if (!rr) return "";
    const hl = rr.heizlast;
    const parts = `Transmission ${fmt(hl.transmission)} W · Lüftung ${fmt(hl.lueftung)} W${hl.manuell ? " · manuell überschrieben" : ""}`;
    const split = rr.fbh_kreise.length ? ` · FBH ${fmt(rr.fbh_leistung)} W · Heizkörper ${fmt(rr.hk_leistung)} W` : "";
    const notes = rr.hinweise.map((h) => `<div class="note warn">${esc(h)}</div>`).join("");
    return `<div class="sum"><span>Heizlast</span><b>${fmt(hl.heizlast)} W</b><small>${parts}${split}</small></div>${notes}`;
  }

  _findRes(kind, id) {
    for (const r of this._results?.rooms || []) {
      const list = kind === "hk" ? r.heizkoerper : r.fbh_kreise;
      const it = list.find((x) => x.id === id);
      if (it) return it;
    }
    return null;
  }

  _hkResultHtml(id) {
    const h = this._findRes("hk", id);
    if (!h) return "";
    const notes = (h.hinweise || []).map((n) => `<div class="note ${h.unterdimensioniert ? "warn" : ""}">${esc(n)}</div>`).join("");
    if (h.durchfluss_lh === undefined) return notes;
    const cur =
      h.durchfluss_aktuell_lh != null
        ? ` · jetzt ca. ${fmt(h.durchfluss_aktuell_lh)} l/h (${h.durchfluss_aktuell_lh > h.durchfluss_lh * 1.15 ? "zu viel" : h.durchfluss_aktuell_lh < h.durchfluss_lh * 0.85 ? "zu wenig" : "passt"})`
        : "";
    return `<div class="sum"><span>Empfohlen</span><b>${esc(h.einstellung ?? "–")}</b>
      <small>${fmt(h.durchfluss_lh)} l/h · Soll ${fmt(h.leistung_soll)} W von ${fmt(h.leistung_auslegung)} W möglich ·
      Rücklauf ${fmt(h.ruecklauf, 1)} °C · Nennleistung ${fmt(h.leistung_nenn)} W (${esc(h.leistung_quelle)})${cur}</small></div>${notes}`;
  }

  _fbhResultHtml(id) {
    const c = this._findRes("fbh", id);
    if (!c) return "";
    return `<div class="sum"><span>Einstellung</span><b>${esc(c.einstellung)}</b>
      <small>${fmt(c.durchfluss_lh)} l/h · ${fmt(c.leistung)} W von max. ${fmt(c.kapazitaet)} W ·
      Kreislänge ${fmt(c.laenge)} m${c.laenge_geschaetzt ? " (geschätzt)" : ""}</small></div>`;
  }

  // Einstellliste -----------------------------------------------------

  _renderList() {
    return `<div class="card"><h2>Einstellliste</h2>
      <p class="hint">Für den Rundgang: Thermostatkopf abnehmen, Voreinstellung am Ventilunterteil einstellen, abhaken. Danach speichern.</p>
      <div data-res="list">${this._listInner()}</div></div>`;
  }

  _listInner() {
    const rows = [];
    (this._results?.rooms || []).forEach((r) => {
      const ri = this._project.rooms.findIndex((x) => x.id === r.id);
      r.heizkoerper.forEach((h) => {
        const hi = this._project.rooms[ri]?.heizkoerper.findIndex((x) => x.id === h.id);
        const done = this._project.rooms[ri]?.heizkoerper[hi]?.erledigt;
        rows.push(`<tr class="${done ? "done" : ""}"><td>${esc(r.name)}</td><td>${esc(h.name)}</td><td>${esc(h.ventil || "–")}</td>
          <td class="c">${esc(h.einstellung_aktuell || "–")}</td><td class="c"><b>${esc(h.einstellung ?? "–")}</b></td>
          <td class="r">${fmt(h.durchfluss_lh)} l/h</td>
          <td class="c"><input type="checkbox" data-path="rooms.${ri}.heizkoerper.${hi}.erledigt" ${done ? "checked" : ""} data-rerender></td></tr>`);
      });
      r.fbh_kreise.forEach((c) => {
        rows.push(`<tr><td>${esc(r.name)}</td><td>${esc(c.name)}</td><td>Fußbodenkreis</td><td class="c">–</td>
          <td class="c"><b>${esc(c.einstellung)}</b></td><td class="r">${fmt(c.durchfluss_lh)} l/h</td><td></td></tr>`);
      });
    });
    if (!rows.length) return `<p>Noch keine Heizflächen erfasst.</p>`;
    return `<table><thead><tr><th>Raum</th><th>Heizfläche</th><th>Ventil</th><th class="c">Jetzt</th><th class="c">Empfohlen</th>
      <th class="r">Soll</th><th class="c">Erledigt</th></tr></thead><tbody>${rows.join("")}</tbody></table>`;
  }
}

const STYLE = `
:host{display:block;min-height:100vh;background:var(--primary-background-color);color:var(--primary-text-color);
  font-family:var(--paper-font-body1_-_font-family, Roboto, sans-serif);--r:18px}
.top{display:flex;align-items:center;gap:12px;padding:8px 16px;background:var(--app-header-background-color,var(--primary-color));
  color:var(--app-header-text-color,#fff);position:sticky;top:0;z-index:2}
.top h1{font-size:20px;font-weight:500;margin:0;flex:1}
.dirty{font-size:12px;padding:4px 10px;border-radius:12px;background:rgba(255,255,255,.2)}
nav{display:flex;gap:8px;padding:12px 16px 0;flex-wrap:wrap;max-width:1100px;margin:0 auto}
.tab{border:none;border-radius:20px;padding:8px 16px;background:var(--card-background-color);color:var(--primary-text-color);cursor:pointer;font-size:14px}
.tab.on{background:var(--primary-color);color:var(--text-primary-color,#fff)}
main{padding:16px;max-width:1100px;margin:0 auto}
.card{background:var(--card-background-color);border-radius:var(--r);padding:16px 20px;margin-bottom:16px;
  box-shadow:var(--ha-card-box-shadow,none);border:1px solid var(--divider-color)}
.card.error{border-color:var(--error-color)}
h2{font-size:17px;margin:0 0 12px;font-weight:500} h3{font-size:15px;margin:20px 0 6px;font-weight:500}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px}
.line{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin:6px 0}
.line .field{width:120px}.line .field.w2{width:220px}.line .field.w3{width:280px}
.field{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--secondary-text-color)}
.inp{display:flex;align-items:center;background:var(--secondary-background-color);border-radius:10px;padding:0 10px;min-height:38px}
.inp input,.inp select{flex:1;min-width:0;border:none;background:transparent;color:var(--primary-text-color);font-size:14px;padding:8px 0;outline:none}
.inp select option{color:#000}
.inp em{font-style:normal;color:var(--secondary-text-color);margin-left:6px;font-size:12px}
.inp:focus-within{outline:2px solid var(--primary-color)}
button,.btn{border:none;border-radius:12px;padding:9px 16px;cursor:pointer;font-size:14px;background:var(--secondary-background-color);color:var(--primary-text-color)}
button.primary{background:var(--primary-color);color:var(--text-primary-color,#fff)}
.top button.primary{background:rgba(255,255,255,.22);color:inherit}
button.wide{width:100%;padding:14px}
button.danger{color:var(--error-color)}
button.add{background:transparent;color:var(--primary-color);padding:6px 0}
button.icon{background:transparent;color:var(--secondary-text-color);padding:8px;min-height:38px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.row.end{justify-content:flex-end;margin-top:16px}
.roomhead{display:flex;align-items:center;gap:10px;cursor:pointer}.roomhead h2{margin:0;flex:1}
.chev{width:16px;color:var(--secondary-text-color)}
.sub{border-left:3px solid var(--divider-color);padding-left:12px;margin:10px 0}
.result{margin-top:6px}
.sum{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px;background:var(--secondary-background-color);border-radius:12px;padding:10px 14px}
.sum span{color:var(--secondary-text-color);font-size:13px}.sum b{font-size:18px}.sum small{flex-basis:100%;color:var(--secondary-text-color)}
.result.room .sum{margin-top:16px}
.note{font-size:13px;margin:6px 0 0;color:var(--secondary-text-color)}
.note.warn{color:var(--warning-color,#e68a00)}
.hint{font-size:12px;color:var(--secondary-text-color);margin:6px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px;margin-bottom:16px}
.tile{background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:var(--r);padding:14px 18px;display:flex;flex-direction:column;gap:4px}
.tile span{font-size:13px;color:var(--secondary-text-color)}.tile b{font-size:22px;font-weight:500}.tile small{color:var(--secondary-text-color)}
.tile.warn{border-color:var(--warning-color,#e68a00)}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--divider-color);vertical-align:top}
th{font-weight:500;color:var(--secondary-text-color);font-size:12px}
.r{text-align:right}.c{text-align:center}
tr.done td{opacity:.55}
.badge{font-size:12px;padding:2px 10px;border-radius:10px;white-space:nowrap}
.badge.ok{background:rgba(67,160,71,.15);color:var(--success-color,#43a047)}
.badge.warn{background:rgba(230,138,0,.15);color:var(--warning-color,#e68a00)}
.empty p{margin:6px 0}
@media (max-width:600px){main{padding:10px}.line .field,.line .field.w2,.line .field.w3{width:calc(50% - 6px)}}
`;

if (!customElements.get("hydraulikabgleich-panel")) customElements.define("hydraulikabgleich-panel", HydraulikabgleichPanel);
