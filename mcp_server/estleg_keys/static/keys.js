"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  out: "M10 4H4v16h6 M9 12h12m-5-5 5 5-5 5",
  add: "M5 12h14M12 5v14",
  key: "M14 13a6 6 0 1 0-3-3L3 18v3h4v-3h3v-2z M16 7h.01",
  activity: "M2 12h5l3-8 4 16 3-8h5",
  calendar: "M4 5h16v16H4z M8 3v4m8-4v4M4 10h16",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6",
  refresh: "M20 5v6h-6 M20 11a8 8 0 1 0-1 6",
  copy: "M9 9h12v12H9z M5 15H3V3h12v2",
  close: "M6 6l12 12M6 18 18 6",
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2 M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
  next: "m9 6 6 6-6 6",
  edit: "M4 16 16 4l4 4L8 20H4zM14 6l4 4",
  pause: "M8 5v14M16 5v14",
  resume: "M7 4v16l13-8Z",
  revoke: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM6 6l12 12",
};
function icon(name) {
  const n = "http://www.w3.org/2000/svg",
    s = document.createElementNS(n, "svg"),
    p = document.createElementNS(n, "path");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  p.setAttribute("d", paths[name]);
  s.append(p);
  return s;
}
document
  .querySelectorAll("[data-icon]")
  .forEach((x) => x.prepend(icon(x.dataset.icon)));
const stateNames = {
  active: "Aktiivne",
  paused: "Peatatud",
  expired: "Aegunud",
  revoked: "Tühistatud",
};
const actions = {
  approve: "Taotlus kinnitatud",
  reject: "Taotlus tagasi lükatud",
  claim: "Kasutaja avas võtme",
  import: "Imporditud",
  create: "Loodud",
  rotate: "Asendatud",
  revoke: "Tühistatud",
  pause: "Peatatud",
  resume: "Aktiveeritud",
  edit: "Muudetud",
};
const num = (n) => n.toLocaleString("et-EE");
const date = (t) =>
  t
    ? new Date(t * 1000).toLocaleString("et-EE", {
        dateStyle: "short",
        timeStyle: "short",
        timeZone: "Europe/Tallinn",
      })
    : "–";
const until = (k) =>
  k.until ? k.until.split("-").reverse().join(".") : "Tähtajatu";
const modal = $("modal"),
  body = $("body");
let data,
  timer,
  busy = false,
  loading = 0;
function node(tag, text, cls) {
  const x = document.createElement(tag);
  if (text != null) x.textContent = text;
  if (cls) x.className = cls;
  return x;
}
function btn(label, fn, cls = "", glyph) {
  const x = node("button", label, cls);
  x.type = "button";
  x.onclick = fn;
  if (glyph) x.prepend(icon(glyph));
  return x;
}
function toast(text) {
  clearTimeout(timer);
  $("toast").textContent = text;
  timer = setTimeout(() => {
    $("toast").textContent = "";
  }, 3500);
}
function warn(id, text) {
  $(id).textContent = text;
  $(id).hidden = !text;
}
async function request(obj) {
  const r = await fetch(
    "/api/keys",
    obj
      ? {
          method: "POST",
          body: JSON.stringify(obj),
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": data.csrf,
          },
        }
      : {},
  );
  if (r.status === 401) {
    location.replace("/");
    throw Error("Seanss on aegunud.");
  }
  const value = await r.json();
  if (!r.ok) throw Error(value.error || "Toiming ebaõnnestus.");
  return value;
}
function showPage() {
  const log = location.hash === "#history";
  const requests = location.hash === "#requests";
  $("requests").hidden = !requests;
  const metrics = location.hash === "#data";
  $("dataset").hidden = !metrics;
  $("keys").hidden = log || requests || metrics;
  if (metrics) loadStatus();
  $("history").hidden = !log;
  for (const [id, active] of [
    ["toKeys", !log && !requests && !metrics],
    ["toData", metrics],
    ["toRequests", requests],
    ["toHistory", log],
  ])
    $(id).setAttribute("aria-current", active ? "page" : "false");
}
const requestStates = {
  ...stateNames,
  pending: "Ootab otsust",
  approved: "Ootab avamist",
  rejected: "Tagasi lükatud",
  cancelled: "Tagasi võetud",
};
function inbox() {
  const pending = data.requests.filter((r) => r.status === "pending");
  $("pending").textContent = String(pending.length);
  $("pending").hidden = !pending.length;
  const everyone = [
    ...pending,
    ...data.requests.filter((r) => r.status !== "pending"),
  ];
  const byName = new Map(data.keys.map((k) => [k.name, k]));
  $("inbox").replaceChildren(
    ...everyone.map((r) => {
      const row = node("article", null, "application");
      const description = node("div");
      description.append(
        node("strong", r.email),
        node("p", r.purpose),
        node(
          "small",
          [
            date(r.created),
            "Taotlus " + r.id.slice(0, 6),
            requestStates[r.status],
            r.rpm ? r.rpm + " päringut/min · " + until(r) : "",
          ]
            .filter(Boolean)
            .join(" · "),
        ),
      );
      const options = buttons();
      if (r.status === "pending")
        options.append(btn("Kinnita", () => form(null, r), "primary"));
      if (["pending", "approved"].includes(r.status)) {
        const revoke = r.status === "approved";
        const label = revoke ? "Võta kinnitus tagasi" : "Lükka tagasi";
        options.append(
          btn(label, () => {
            open(label + "?");
            body.append(
              node("strong", r.email),
              node("p", r.purpose),
              node(
                "p",
                "Taotleja näeb otsust oma kontol ega saa selle taotlusega võtit avada.",
              ),
              buttons(
                btn(
                  label,
                  () => submit({ action: "reject", id: r.id }),
                  "danger",
                ),
                btn("Loobu", close),
              ),
            );
          }),
        );
      }
      if (r.name && byName.has(r.name)) {
        const key = byName.get(r.name);
        key.email = r.email;
        options.append(btn(key.name, () => detail(key), "", "key"));
      }
      row.append(description, options);
      return row;
    }),
  );
  if (!everyone.length)
    $("inbox").append(
      node("p", "Ühtegi taotlust pole veel esitatud.", "empty"),
    );
}
$("refreshRequests").onclick = load;
function stats() {
  inbox();
  const keys = data.keys;
  $("email").textContent = data.email;
  $("avatar").textContent = data.email[0].toUpperCase();
  $("active").textContent = keys.filter((k) => k.status === "active").length;
  $("keysCount").textContent = " / " + keys.length;
  const counts = data.days.map((_, i) =>
    keys.reduce((a, k) => a + k.daily[i], 0),
  );
  $("today").textContent = num(counts.at(-1));
  $("denied").textContent = "lubatud";
  $("week").textContent = num(counts.reduce((x, y) => x + y, 0));
  $("bars").replaceChildren(
    ...counts.map((n, i) => {
      const meter = node("span");
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 10 40");
      svg.setAttribute("aria-hidden", "true");
      const rect = document.createElementNS(svg.namespaceURI, "rect");
      const h = 3 + Math.round((37 * n) / Math.max(1, ...counts));
      for (const [k, v] of Object.entries({
        y: 40 - h,
        width: 10,
        height: h,
        rx: 2,
      }))
        rect.setAttribute(k, v);
      svg.append(rect);
      meter.append(svg);
      meter.title = data.days[i] + " · " + num(n);
      meter.setAttribute("aria-label", meter.title);
      return meter;
    }),
  );
  $("events").replaceChildren(
    ...data.history.map((e) => {
      const row = node("div", null, "log");
      row.append(
        node("strong", e.name),
        node("span", actions[e.action]),
        node("small", e.actor === "import" ? "Algne võtmefail" : e.actor),
        node("small", date(e.at)),
      );
      return row;
    }),
  );
  if (!data.history.length)
    $("events").append(node("p", "Tegevusi veel pole.", "empty"));
}
function render() {
  if (!data) return;
  const q = $("search").value.toLocaleLowerCase().trim(),
    status = $("status").value;
  const keys = data.keys.filter(
    (k) =>
      (!status || status === k.status) &&
      [k.name, k.owner, k.hint, k.email || ""].some((v) =>
        v.toLocaleLowerCase().includes(q),
      ),
  );
  $("count").textContent =
    keys.length === 1 ? "1 võti" : keys.length + " võtit";
  $("rows").replaceChildren(
    ...keys.map((k) => {
      const row = btn("", () => detail(k), "row item"),
        name = node("span", null, "who");
      name.append(
        node("strong", k.name),
        node("small", k.email || k.owner || "Kasutaja määramata"),
      );
      row.append(name, node("span", stateNames[k.status], "badge " + k.status));
      for (const [label, value] of [
        ["Piir minutis", num(k.rpm)],
        ["Päringud", num(k.hits)],
        ["Viimati", date(k.last)],
        ["Kehtib kuni", until(k)],
      ]) {
        const cell = node("span", value, "value");
        cell.prepend(node("small", label));
        row.append(cell);
      }
      row.append(icon("next"));
      return row;
    }),
  );
  if (!keys.length)
    $("rows").append(
      node(
        "p",
        data.keys.length
          ? "Ükski võti ei vasta otsingule."
          : "Alustamiseks loo esimene võti.",
        "empty",
      ),
    );
}
async function load() {
  const seq = ++loading;
  try {
    const result = await request();
    if (seq !== loading) return;
    data = result;
    stats();
    render();
    warn("error", "");
    $("new").disabled = false;
  } catch (e) {
    warn("error", e.message);
  }
}
function open(title) {
  $("modalTitle").textContent = title;
  warn("formError", "");
  body.replaceChildren();
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  $("close").focus();
}
function close() {
  if (!busy) modal.close();
}
modal.oncancel = (e) => {
  if (busy) e.preventDefault();
};
modal.onclose = () => {
  body.replaceChildren();
  warn("formError", "");
};
$("close").onclick = close;
async function copy(value, button) {
  try {
    await navigator.clipboard.writeText(value);
    if (button) button.textContent = "Kopeeritud";
    else toast("Aadress kopeeritud.");
  } catch {
    if (button) warn("formError", "Vali võti ja kopeeri käsitsi.");
    else toast("Kopeeri aadress käsitsi.");
  }
}
async function submit(obj) {
  if (busy) return;
  busy = true;
  modal.querySelectorAll("button").forEach((x) => (x.disabled = true));
  try {
    const result = await request(obj);
    if (obj.action === "logout") {
      location.replace("/");
      return;
    }
    if (result.token) {
      open(obj.action === "rotate" ? "Võti asendatud" : "Võti loodud");
      body.append(
        node(
          "p",
          "Salvesta võti kohe paroolihaldurisse. Seda näidatakse ainult praegu.",
        ),
      );
      const secret = node("textarea");
      secret.value = result.token;
      secret.readOnly = true;
      secret.spellcheck = false;
      secret.setAttribute("aria-label", "Uus API-võti");
      secret.onclick = () => secret.select();
      const c = btn(
        "Kopeeri võti",
        () => copy(secret.value, c),
        "primary",
        "copy",
      );
      body.append(
        secret,
        node(
          "p",
          "Kasuta MCP päringu Authorization-päises vormi Bearer <võti>.",
          "hint",
        ),
        buttons(c, btn("Sulge", close)),
      );
      secret.focus();
      secret.select();
    } else {
      modal.close();
      toast("Muudatus salvestatud.");
    }
    await load();
  } catch (e) {
    warn(modal.open ? "formError" : "error", e.message);
  } finally {
    busy = false;
    modal.querySelectorAll("button").forEach((x) => (x.disabled = false));
  }
}
function buttons(...children) {
  const box = node("div", null, "buttons");
  box.append(...children);
  return box;
}
function form(k, review) {
  open(review ? "Kinnita taotlus" : k ? "Muuda võtit" : "Loo API-võti");
  const f = node("form");
  function field(label, id, value, type = "text") {
    const l = node("label", label),
      x = node("input");
    x.name = id;
    x.type = type;
    x.autocomplete = "off";
    x.value = value;
    x.required = type !== "date";
    l.append(x);
    f.append(l);
    return x;
  }
  let name, owner;
  if (review) {
    f.append(
      node("strong", review.email),
      node("p", review.purpose),
      node("p", "Kasutaja saab võtme üks kord oma kontol avada."),
    );
  } else {
    name = field("Võtme nimi", "name", k?.name || "");
    name.maxLength = 64;
    name.readOnly = !!k;
    name.spellcheck = false;
    name.pattern = "[A-Za-z0-9][A-Za-z0-9._\\-]{0,63}";
    name.placeholder = "nt partner-codex…";
    name.title = "Ladina tähed, numbrid, punkt, sidekriips või alakriips";
    owner = field("Kasutaja või organisatsioon", "owner", k?.owner || "");
    owner.maxLength = 100;
    if (k?.email) owner.readOnly = true;
  }
  const rpm = field("Päringuid minutis", "rpm", k?.rpm ?? 60, "number");
  rpm.min = 1;
  rpm.max = 10000;
  const end = field(
    "Kehtib kuni (valikuline)",
    "until",
    k?.until || "",
    "date",
  );
  end.min = data.days.at(-1);
  f.append(
    node(
      "small",
      "Tähtaeg lõpeb valitud päeva lõpus Eesti aja järgi. Tühi väli jätab võtme tähtajatuks.",
    ),
  );
  const ok = node(
    "button",
    review ? "Kinnita taotlus" : k ? "Salvesta" : "Loo võti",
    "primary",
  );
  ok.type = "submit";
  f.append(buttons(ok, btn("Loobu", k ? () => detail(k) : close)));
  f.onsubmit = (e) => {
    e.preventDefault();
    if (review)
      return submit({
        action: "approve",
        id: review.id,
        rpm: Number(rpm.value),
        until: end.value,
      });
    submit({
      action: k ? "edit" : "create",
      id: k?.id,
      revision: k?.revision,
      name: name.value.trim(),
      owner: owner.value.trim(),
      rpm: Number(rpm.value),
      until: end.value,
    });
  };
  body.append(f);
  (review || k?.email ? rpm : k ? owner : name).focus();
}
function detail(k) {
  open(k.name);
  body.append(node("span", stateNames[k.status], "badge " + k.status));
  const dl = node("dl");
  for (const [key, val] of [
    ["Kasutaja", k.email || k.owner || "Määramata"],
    ["Võtme lõpp", k.hint ? "•••••" + k.hint : "Imporditud võti"],
    ["Loodud", date(k.created)],
    ["Viimati asendatud", date(k.rotated)],
    ["Kehtib kuni", until(k)],
    ["Päringuid minutis", num(k.rpm)],
    ["Lubatud päringud", num(k.hits)],
    ["Piirangu tõttu tagasi lükatud", num(k.limited)],
    ["Viimati kasutatud", date(k.last)],
  ]) {
    dl.append(node("dt", key), node("dd", val));
  }
  body.append(dl);
  if (k.state === "revoked") return;
  body.append(buttons(btn("Muuda", () => form(k), "", "edit")));
  const options = body.lastChild;
  function action(label, kind, desc, glyph, cls = "") {
    options.append(
      btn(
        label,
        () => {
          open(label + "?");
          body.append(
            node("strong", k.name),
            node("p", desc),
            buttons(
              btn(
                label,
                () => submit({ action: kind, id: k.id, revision: k.revision }),
                cls || "primary",
              ),
              btn("Loobu", () => detail(k)),
            ),
          );
        },
        cls,
        glyph,
      ),
    );
  }
  if (k.status !== "expired") {
    if (k.state === "paused")
      action(
        "Aktiveeri",
        "resume",
        "Selle võtmega saab kohe jälle päringuid teha.",
        "resume",
      );
    else
      action(
        "Peata",
        "pause",
        "Uued päringud blokeeritakse. Võtme saab hiljem uuesti aktiveerida.",
        "pause",
      );
    if (!k.email)
      action(
        "Asenda",
        "rotate",
        "Vana võti kaotab kohe kehtivuse. Uus võti kuvatakse ühe korra. Oleku ja piirangud jätame samaks.",
        "refresh",
      );
  }
  action(
    "Tühista võti",
    "revoke",
    "Võti kaotab kohe kehtivuse ja seda ei saa taastada. Kasutusajalugu säilib.",
    "revoke",
    "danger",
  );
}
$("new").onclick = () => form();
$("address").onclick = () => copy("https://mcp.estleg.ee/mcp");
$("logout").onclick = () =>
  data ? submit({ action: "logout" }) : location.reload();
$("refresh").onclick = load;
$("search").oninput = render;
$("status").onchange = render;
window.onhashchange = () => {
  showPage();
  load();
};
window.onpageshow = (e) => {
  if (e.persisted) location.reload();
};
window.onpagehide = () => {
  body.replaceChildren();
  document.body.hidden = true;
};
const sourceLabels = {
  laws: "Seadused",
  riik: "Riigi määrused",
  kov: "KOV määrused",
  resolutions: "Otsused",
  riigikogu: "Riigikogu",
  eis: "EIS",
  oiguskantsler: "Õiguskantsler",
  riigikohus: "Riigikohus",
  eurlex: "EUR-Lex",
  curia: "CURIA",
};
const statusLabels = {
  partial: "Osaline",
  complete: "Valmis",
  unmatched: "Teine väljaanne",
  unavailable: "Puudub",
  running: "Töös",
  fetched: "Laaditud",
  weekly_cache: "Nädalakoopia",
  fallback: "Varasem koopia",
  staged: "Imporditud",
  healthy: "Korras",
  unhealthy: "Tõrge",
  starting: "Käivitub",
  stopped: "Peatatud",
  pass: "Läbitud",
  failed: "Ebaõnnestus",
  error: "Tehniline tõrge",
  resource: "Mälupiir",
  unverified: "Kinnitamata",
};
const checks = {
  parity: "MCP, JSON-LD ja Fuseki · RT kirjete vastavus",
  freshness: "Allikate värskus",
  schema: "Riigi Teataja XML-skeem",
  fidelity: "RT teksti võrdlus · 25 akti valim",
  json: "JSON-LD valideerimine",
  versions: "Muudatuste versiooniseosed",
  combined: "Koondontoloogia",
  coverage: "Algtekstide katvus",
  accuracy: "Võrdlus kontrollkogumiga",
  typing: "Sõlmede tüübid",
  invariants: "Andmestiku regressioonitestid",
  "shacl-laws": "SHACL · seadused",
  "shacl-kov": "SHACL · KOV",
  "shacl-curia": "SHACL · CURIA",
  "shacl-riigikohus": "SHACL · Riigikohus",
  "shacl-eurlex": "SHACL · EUR-Lex",
  "shacl-drafts": "SHACL · eelnõud",
  "shacl-sidecars": "SHACL · lisakihid",
};
function tag(state) {
  const ok = ["pass", "fetched", "healthy", "complete", "staged"].includes(
    state,
  );
  const alert = [
    "partial",
    "fallback",
    "failed",
    "error",
    "unhealthy",
    "resource",
    "stopped",
    "unverified",
    "unmatched",
    "unavailable",
  ].includes(state);
  return node(
    "span",
    statusLabels[state] || (state ? "Teadmata" : "Ootel"),
    "indicator " + (ok ? "good" : alert ? "attention" : ""),
  );
}
function statusGrid(name, labels, rows) {
  const zone = node("div", null, "list reportGrid");
  zone.tabIndex = 0;
  zone.setAttribute("role", "region");
  zone.setAttribute("aria-label", name);
  const t = node("table");
  const tr = t.createTHead().insertRow();
  for (const label of labels) {
    const th = node("th", label);
    th.scope = "col";
    tr.append(th);
  }
  const b = t.createTBody();
  for (const values of rows) {
    const r = b.insertRow();
    for (const v of values) r.insertCell().append(v ?? "–");
  }
  zone.append(t);
  return zone;
}
const localTime = (value) => (value ? date(Date.parse(value) / 1000) : "–");
function drawStatus(report) {
  const { active: a, trial: t, services, generated, free_gib } = report;
  const root = document.createDocumentFragment();
  function note(text, highlight = false) {
    root.append(node("p", text, highlight ? "issue" : "context"));
  }
  const age = Date.now() - Date.parse(generated);
  if (!Number.isFinite(age) || age > 300000 || age < -60000)
    note("Seisuinfo on aegunud. Allpool on viimane teadaolev seis.", true);
  const cards = node("div", null, "summary");
  for (const [label, value, extra] of [
    [
      a.mcp_aligned === false || a.fuseki_aligned === false
        ? "Andmekihi väljaanne"
        : "Aktiivne väljaanne",
      a.release,
      num(a.records) + " lähtekirjet · " + num(a.sections) + " paragrahvi",
    ],
    [
      "Fuseki · " + a.graphs + " graafi",
      num(a.quads),
      "RDF-väidet · vaba ruumi " + num(free_gib) + " GiB",
    ],
    [
      "Viimane prooviuuendus",
      statusLabels[t.status] || "Teadmata",
      localTime(t.completed) + " · avaldamata",
    ],
  ]) {
    const card = node("div");
    card.append(node("p", label), node("strong", value), node("small", extra));
    cards.append(card);
  }
  const health = node("div", null, "health");
  for (const [k, v] of Object.entries({
    data: "Andmed",
    "mcp-http": "MCP",
    fuseki: "Fuseki",
    updater: "Uuendaja",
  })) {
    const block = node("span", v + " ");
    block.append(tag(services[k]));
    health.append(block);
  }
  root.append(cards, health);
  if (a.mcp_aligned === false || a.fuseki_aligned === false)
    note(
      [a.mcp_aligned === false && "MCP", a.fuseki_aligned === false && "Fuseki"]
        .filter(Boolean)
        .join(" ja ") +
        " kasutab andmekihist erinevat väljaannet. Enne avaldamist tuleb versioonid ühtlustada.",
      true,
    );
  if (
    t.attempt &&
    (["failed", "running"].includes(t.attempt.status) ||
      Date.now() - Date.parse(t.attempt.started) > 28 * 3600000)
  )
    note(
      "Viimane käivitus " +
        localTime(t.attempt.started) +
        " · " +
        (statusLabels[t.attempt.status] || "teadmata") +
        ". Tabel näitab viimast lõpetatud proovi.",
      true,
    );
  if (t.status === "unmatched" || t.status === "unavailable")
    note("Aktiivsele väljaandele vastavat prooviraportit ei saa kuvada.", true);
  const eis = t.sources.eis;
  if (eis?.status === "fallback")
    note(
      "EIS-i viimase kinnitatud väljavõtte kuupäev on " +
        eis.as_of +
        ". " +
        (eis.waiting
          ? "Uuendaja ootab kõigi kolme menetlusetapi lubatud täisväljavõtet."
          : "Uut väljavõtet ei õnnestunud kinnitada. Kontrolli kuupäeva, menetlusetappe ja puuduvaid tunnuseid."),
      true,
    );
  const moved = t.sources.oiguskantsler?.rotated;
  if (moved)
    note(
      "Õiguskantsleri loendi esimeselt lehelt teisele liikunud seisukohti on " +
        num(moved) +
        ". Nende pealkiri, kuupäev ja dokumendilink kattuvad varasemaga.",
    );
  const stale = report.checks.freshness?.overdue || [];
  if (stale.length)
    note(
      "Värskuse tähtaja ületanud andmed · " +
        stale
          .map(
            (x) =>
              (x.name === "kohtud" ? "Alamastme kohtud" : x.name) +
              " (" +
              x.day +
              ", " +
              x.age +
              " p, piir " +
              x.limit +
              " p)",
          )
          .join(" · "),
      true,
    );
  const quality = report.checks.json;
  const freshness = report.checks.freshness;
  if (freshness?.changed_xml?.length)
    note(
      "Riigi Teataja XML erineb väljaande failist (" +
        freshness.changed_xml.join(", ") +
        "). Nende aktide paragrahvid kattuvad. Enne uue väljaande avaldamist kontrolli XML-i erinevust.",
      true,
    );
  if (freshness?.fixture)
    note(
      "Alamastme kohtute näidis kattub testfailiga. See ei näita uute kohtulahendite kättesaadavust.",
    );
  if (
    quality?.release_catalogue &&
    quality.release_catalogue !== quality.embedded_catalogue
  )
    note(
      "Serveri kataloogis on " +
        num(quality.release_catalogue) +
        " faili. Algse väljaande kataloogis on veel vana arv " +
        num(quality.embedded_catalogue) +
        ".",
    );
  if (quality?.unresolved)
    note("Lahendamata siseviiteid on " + num(quality.unresolved) + ".", true);
  if (quality?.extra)
    note(
      "Koondgraafis on " +
        num(quality.extra) +
        " tunnust, mida lähtefailides ei leidu.",
      true,
    );
  if (quality?.catalogue)
    note(
      "Kataloogi järgi on " +
        num(quality.catalogue) +
        " faili. Kontroll leidis " +
        num(quality.expected) +
        ".",
      true,
    );
  const candidate = t.candidate;
  if (candidate) {
    const phases = {
      building: "Koostamisel",
      checking: "Kontrollid käivad",
      probing: "MCP ja Fuseki proov",
      archiving: "Arhiivi kontroll",
      held: "Avaldamine peatatud",
      review: "Ootab ülevaatust",
      failed: "Koostamine ebaõnnestus",
      stale: "Varasema proovi tulemus",
    };
    const reasons = {
      eis_fallback: "EIS-i uus väljavõte on kinnitamata",
      eis_missing: "EIS-i menetluskirjeid on puudu",
      oiguskantsler_fallback: "õiguskantsleri loend on kinnitamata",
      oiguskantsler_missing: "õiguskantsleri loendist puudub varasem seisukoht",
      mcp_split: "MCP ja andmekihi väljaanded erinesid kontrolli ajal",
      partial_trial: "uuendus on osaline",
      json_review: "JSON-LD vajab ülevaatust",
      xml_review: "Riigi Teataja XML on muutunud",
      eurlex_titles: "EUR-Lexi pealkirjad vajavad võrdlust",
      tests_incomplete: "andmestiku testid on puudulikud",
      checks_incomplete: "kontrollid ei läbinud kõiki etappe",
      rollback_unverified: "eelmise väljaande taastamine on kontrollimata",
      catalogue: "kataloogi loendurid erinevad",
      low_space: "kettaruumi napib",
      new_graphs_required:
        "uued redaktsioonid vajavad graafide uuesti koostamist",
      old_observation: "allikaseis on vananenud",
      stale_trial: "tänane proov puudub",
      expired_cache: "allika vahemälu on aegunud",
      superseded_trial: "viimane katse on lõpetamata",
      missing_rt_inventory: "tänane RT loend puudub",
      baseline_changed: "aktiivne väljaanne muutus",
      build_failed: "täpsem põhjus on serveri logis",
    };
    root.append(node("h2", "Järgmise väljaande kandidaat"));
    note(
      [
        phases[candidate.stage] || "Teadmata",
        candidate.candidate,
        candidate.base && "alus " + candidate.base,
        localTime(candidate.updated),
      ]
        .filter(Boolean)
        .join(" · "),
      ["failed", "held", "stale"].includes(candidate.stage),
    );
    if (candidate.total)
      note(
        "Läbitud " +
          num(candidate.passed) +
          " kontrolli " +
          num(candidate.total) +
          "-st" +
          (candidate.tests
            ? " · " + num(candidate.tests) + " andmestiku testi"
            : "") +
          (candidate.rollback ? " · Eraldatud taastamisproov läbitud" : ""),
      );
    const details = (candidate.reasons || [])
      .map((k) => reasons[k])
      .filter(Boolean);
    if (details.length) note(details.join(" · "));
    note(
      "Koostamine algab kell 07.30 Eesti aja järgi. Automaatavaldamine on väljas.",
    );
  }
  root.append(node("h2", "Andmeallikad"));
  note(
    "Uuendaja käivitub iga päev kell 04.15 Eesti aja järgi. Proov ei muuda avaldatud andmeid. Muutused näitavad lisandunud, muutunud ja puuduvate kirjete arvu.",
  );
  root.append(
    statusGrid(
      "Andmeallikad",
      [
        "Allikas",
        "Kirjeid",
        "Allikaseis",
        "Graafi indeks",
        "Proovi seis",
        "Muutused (+ / Δ / −)",
        "Proovi tulemus",
      ],
      Object.entries(sourceLabels).map(([id, label]) => {
        const row = a.sources[id],
          trial = t.sources[id];
        return [
          label,
          row ? num(row.records) : "Puudub",
          row?.as_of,
          row?.graph,
          trial?.as_of,
          trial
            ? [trial.added, trial.changed, trial.missing].map(num).join(" / ")
            : "–",
          tag(trial?.status),
        ];
      }),
    ),
  );
  root.append(node("h2", "Aktiivse väljaande kontrollid"));
  note(
    "Igapäevased kontrollid algavad kell 05.00 ja põhjalik valideerimine kell 06.00. Ootel kontrollil pole veel tulemust.",
  );
  const gaps = report.checks.accuracy?.insufficient || [];
  if (gaps.length) {
    const layers = {
      altLabelFolds: "Alternatiivsed nimetused",
      competence: "Pädevus",
      courtLinks: "Kohtulahendite seosed",
      crossReferences: "Ristviited",
      deontic: "Normide liigid",
      eurovoc: "EuroVoc",
      sanctions: "Sanktsioonid",
      targetGroup: "Sihtrühmad",
    };
    note(
      "Täpsuse hindamiseks on kinnitatud liiga vähe näiteid. " +
        gaps
          .map(
            (g) =>
              (layers[g.layer] || g.layer) +
              " (" +
              num(g.count) +
              " / " +
              num(g.needed) +
              ")",
          )
          .join(" · "),
      true,
    );
  }
  root.append(
    statusGrid(
      "Kontrollid",
      ["Kontroll", "Tulemus", "Kontrolli aeg", "Täpsustus"],
      Object.entries(checks).map(([id, label]) => {
        const c = report.checks[id];
        let extra =
          c?.files != null
            ? num(c.files) +
              " faili · " +
              num(c.errors ?? 0) +
              " viga · " +
              num(c.warnings ?? 0) +
              " hoiatust"
            : "";
        if (id === "freshness" && c?.matched_sections)
          extra = num(c.matched_sections) + " paragrahvi kattus";
        if (id === "invariants" && c?.passed != null)
          extra =
            num(c.passed) +
            " läbitud · " +
            num(c.failed || 0) +
            " nurjunud · " +
            num(c.skipped || 0) +
            " vahele jäetud";
        if (c?.status === "running" && c.previous)
          extra =
            "Eelmine tulemus · " + (statusLabels[c.previous.status] || "–");
        if (c?.completed && Date.now() - Date.parse(c.completed) > 28 * 3600000)
          extra += " · Aegunud";
        return [
          label,
          tag(c?.status),
          localTime(c?.completed || c?.started),
          extra,
        ];
      }),
    ),
  );
  root.append(node("h2", "Lõpetatud prooviuuendused"));
  if (t.history.length)
    root.append(
      statusGrid(
        "Uuendused",
        ["Lõpetatud", "Lähtekirjeid", "Varasemaid koopiaid", "Tulemus"],
        t.history.map((e) => [
          localTime(e.completed),
          num(e.records),
          e.fallback,
          tag(e.fallback ? "partial" : "complete"),
        ]),
      ),
    );
  else note("Selle väljaande proovide ajalugu puudub.");
  $("metrics").replaceChildren(root);
  $("dataTime").textContent =
    "Seis " +
    localTime(generated) +
    " · Eesti aeg · vaade uueneb iga kahe minuti järel";
}
async function loadStatus() {
  const button = $("refreshData");
  if (button.disabled || $("dataset").hidden) return;
  button.disabled = true;
  try {
    const response = await fetch("/api/data", { cache: "no-store" });
    if (response.status === 401) {
      location.replace("/");
      return;
    }
    if (!response.ok) throw Error();
    drawStatus(await response.json());
  } catch {
    $("metrics").replaceChildren();
    $("dataTime").textContent =
      "Andmeseis pole kättesaadav. Proovi mõne aja pärast uuesti.";
  } finally {
    button.disabled = false;
  }
}
$("refreshData").onclick = loadStatus;
setInterval(() => {
  if (!document.hidden) loadStatus();
}, 120000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) loadStatus();
});
showPage();
load();
