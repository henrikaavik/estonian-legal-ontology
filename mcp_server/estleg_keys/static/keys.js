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
  $("keys").hidden = log || requests;
  $("history").hidden = !log;
  for (const [id, active] of [
    ["toKeys", !log && !requests],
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
showPage();
load();
