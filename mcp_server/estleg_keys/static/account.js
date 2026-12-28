"use strict";
const $ = (id) => document.getElementById(id);
const dialog = $("dialog"),
  secret = $("secret");
const states = {
  pending: [
    "Ootab otsust",
    "Haldaja vaatab sinu taotluse läbi. Otsust näed siin, kui lehte värskendad.",
  ],
  approved: [
    "Taotlus on kinnitatud",
    "Ava võti siis, kui saad selle kohe paroolihaldurisse salvestada. Näitame võtit ühe korra.",
  ],
  active: [
    "Võti on aktiivne",
    "Kasuta võtit oma MCP-rakenduses. Kui võti on kadunud, tühista see ja esita uus taotlus.",
  ],
  paused: [
    "Kasutus on peatatud",
    "Haldaja on võtme kasutamise ajutiselt peatanud.",
  ],
  expired: ["Kehtivusaeg lõppes", "Vajadusel esita uus taotlus."],
  rejected: [
    "Taotlus jäeti rahuldamata",
    "Kui soovid uuesti taotleda, täpsusta kasutuseesmärki.",
  ],
  cancelled: ["Taotlus on tagasi võetud", ""],
  revoked: ["Võti on tühistatud", "Seda võtit ei saa enam kasutada."],
};
let state,
  busy = false;
function item(tag, text) {
  const n = document.createElement(tag);
  n.textContent = text;
  return n;
}
function action(text, fn, cls = "") {
  const b = item("button", text);
  b.type = "button";
  b.className = cls;
  b.onclick = fn;
  return b;
}
async function request(data) {
  const r = await fetch(
    "/api/account",
    data
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": state.csrf,
          },
          body: JSON.stringify(data),
        }
      : {},
  );
  if (r.status === 401) {
    location.replace("/");
    throw Error("Seanss on aegunud.");
  }
  const response = await r.json();
  if (!r.ok) throw Error(response.error || "Toiming ebaõnnestus.");
  return response;
}
function confirmation(title, description, label, data) {
  $("dialogTitle").textContent = title;
  $("description").textContent = description;
  $("confirm").textContent = label;
  $("confirm").className = "danger";
  $("confirm").onclick = () => {
    dialog.close();
    update(data);
  };
  $("dismiss").textContent = "Loobu";
  dialog.showModal();
  $("dismiss").focus();
}
function showKey(key) {
  $("dialogTitle").textContent = "Sinu API-võti";
  $("description").textContent =
    "Salvesta võti kohe paroolihaldurisse. Kui sulged akna, ei saa seda enam avada.";
  secret.value = key;
  secret.hidden = false;
  $("confirm").className = "primary";
  $("confirm").textContent = "Kopeeri võti";
  $("confirm").onclick = async () => {
    try {
      await navigator.clipboard.writeText(secret.value);
      $("confirm").textContent = "Kopeeritud";
    } catch {
      secret.select();
      $("description").textContent =
        "Kopeeri valitud võti käsitsi ja salvesta see enne akna sulgemist.";
    }
  };
  $("dismiss").textContent = "Sulge";
  dialog.showModal();
  secret.focus();
  secret.select();
}
function clearSecret() {
  secret.value = "";
  secret.hidden = true;
  $("confirm").onclick = null;
}
dialog.onclose = clearSecret;
$("dismiss").onclick = () => dialog.close();
const date = (t) =>
  new Date(t * 1000).toLocaleDateString("et-EE", {
    timeZone: "Europe/Tallinn",
  });
function render() {
  $("identity").textContent = state.email;
  const panel = $("current");
  const open = (r) =>
    ["pending", "approved", "active", "paused"].includes(r.status);
  const req = state.requests.find(open) || state.requests[0];
  $("apply").hidden = !!req && open(req);
  panel.hidden = !req;
  panel.replaceChildren();
  if (req) {
    const [title, desc] = states[req.status];
    panel.append(
      item("h2", title),
      item("p", desc),
      item("small", "Taotlus · " + date(req.created)),
      item("blockquote", req.purpose),
    );
    if (req.hint) panel.append(item("strong", "Võtme lõpp · •••••" + req.hint));
    if (req.rpm)
      panel.append(
        item(
          "p",
          req.rpm +
            " päringut minutis · " +
            (req.until
              ? "Kehtib kuni " + req.until.split("-").reverse().join(".")
              : "Tähtajatu"),
        ),
      );
    const actions = item("div", "");
    actions.className = "buttons";
    const id = req.id;
    if (req.status === "approved")
      actions.append(
        action("Ava võti", () => update({ action: "claim", id }), "primary"),
      );
    if (["pending", "approved"].includes(req.status))
      actions.append(
        action("Võta taotlus tagasi", () =>
          confirmation(
            "Võtad taotluse tagasi?",
            "Uue võtme saamiseks pead esitama uue taotluse.",
            "Võta tagasi",
            { action: "cancel", id },
          ),
        ),
      );
    if (["active", "paused"].includes(req.status))
      actions.append(
        action(
          "Tühista võti",
          () =>
            confirmation(
              "Tühistad võtme?",
              "Võti kaotab kohe kehtivuse ja seda ei saa taastada.",
              "Tühista võti",
              { action: "revoke", id },
            ),
          "danger",
        ),
      );
    if (actions.childElementCount) panel.append(actions);
  }
  const past = state.requests.filter((r) => r !== req);
  $("past").hidden = past.length === 0;
  $("archive").replaceChildren(
    ...past.map((r) => {
      const row = item("article", "");
      row.append(
        item("strong", date(r.created) + " · " + states[r.status][0]),
        item("p", r.purpose),
      );
      return row;
    }),
  );
}
async function update(data) {
  if (busy) return;
  busy = true;
  $("notice").textContent = "";
  $("error").hidden = true;
  document
    .querySelectorAll("main button, #logout")
    .forEach((b) => (b.disabled = true));
  try {
    if (data) {
      const result = await request(data);
      if (["logout", "delete_account"].includes(data.action)) {
        location.replace("/");
        return;
      }
      if (data.action === "apply") $("apply").reset();
      if (result.token) showKey(result.token);
    }
    state = await request();
    render();
    $("notice").textContent =
      {
        apply: "Taotlus on esitatud.",
        cancel: "Taotlus on tagasi võetud.",
        revoke: "Võti on tühistatud.",
      }[data?.action] || "";
  } catch (e) {
    $("error").textContent =
      e.message + " Värskenda lehte, et kontrollida konto olekut.";
    $("error").hidden = false;
  } finally {
    busy = false;
    document
      .querySelectorAll("main button, #logout")
      .forEach((b) => (b.disabled = false));
  }
}
$("refresh").onclick = () => update();
$("apply").onsubmit = (e) => {
  e.preventDefault();
  update({ action: "apply", purpose: $("purpose").value });
};
$("logout").onclick = () =>
  state ? update({ action: "logout" }) : location.reload();
$("delete").onclick = () =>
  confirmation(
    "Kustutad EstLegi konto?",
    "Sinu profiil ja taotlused kustutatakse ning konto võtmed kaotavad kehtivuse. Seda ei saa tagasi võtta.",
    "Kustuta konto",
    { action: "delete_account" },
  );
window.onpagehide = () => {
  clearSecret();
  document.body.hidden = true;
};
window.onpageshow = (e) => {
  if (e.persisted) location.reload();
};
update();
