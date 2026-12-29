"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("lookup");
const mode = () => form.elements.mode.value;
const key = byId("key");
const question = byId("question");
const output = byId("output");
const answer = byId("answer");
const copy = byId("copy");
const plain = byId("plain");
const intent = {
  explain: "Küsi lihtsat selgitust koos viidetega sätte lõigetele.",
  analyse:
    "Uuri normi kohaldamise eeldusi, erandeid ja seoseid teiste sätetega.",
  compare: "Võrdle sama paragrahvi sõnastust kahel kuupäeval.",
  cases: "Leia paragrahviga seotud Riigikohtu lahendite numbrid ja lingid.",
  custom:
    "Lisa oma küsimus. EstLeg paneb selle kokku sätte teksti ja allikaviidetega.",
};
const instructions = {
  explain:
    "Selgita sätet lihtsas eesti keeles. Too üks näide ning viita vastavatele lõigetele.",
  analyse:
    "Analüüsi normi eesmärki, kohaldamise eeldusi, õiguslikke tagajärgi ja erandeid. Erista sätte tekst tõlgendusest. Selgita, milliseid seotud sätteid peaks lisaks kontrollima.",
  compare:
    "Võrdle sätte sõnastust kahel kuupäeval lõigete kaupa. Näita lisandunud, eemaldatud ja muutunud teksti ning võimalikke tagajärgi. Kui tekst on sama, ütle seda.",
  cases:
    "Uuri nimetatud Riigikohtu lahendite seost selle sättega. Esita kohtu seisukoht üksnes siis, kui saad lugeda lahendi teksti ja viidata selle punktile. Kui sul puudub ligipääs, anna kontrollimiseks küsimused. Ära järelda lahendi sisu üksnes viitest.",
};
let result = null;
let selectedLaw = null;
byId("law").addEventListener("input", () => {
  selectedLaw = null;
});

function add(parent, tag, text, cls) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (cls) item.className = cls;
  parent.append(item);
  return item;
}

function source(parent, url, title) {
  if (!url) return;
  const link = add(parent, "a", title + " ↗");
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
}

function dateET(iso) {
  return iso.split("-").reverse().join(".");
}

function clearResult() {
  result = null;
  byId("progress").textContent = "";
  output.replaceChildren();
  answer.hidden = copy.hidden = true;
  plain.value = "";
  byId("error").hidden = true;
  byId("copy-status").textContent = "";
  byId("preview").open = false;
}

function fail(text) {
  byId("error").textContent = text;
  byId("error").hidden = false;
}

function choices(rows, unresolved) {
  byId("kind").textContent = "Seaduste otsing";
  byId("result-title").textContent = "Vali seadus";
  byId("preview").hidden = byId("how").hidden = copy.hidden = true;
  add(
    output,
    "p",
    unresolved
      ? "Selle nime ja numbriga sätet ei leitud. Vali seadus ja kontrolli paragrahvi numbrit."
      : "Vali pealkiri ja täpsusta paragrahvi. Kui vajalikku seadust pole esimese kaheksa seas, täpsusta nime.",
    "meta",
  );
  const list = add(output, "ul");
  for (const row of rows) {
    const li = add(list, "li");
    const button = add(
      li,
      "button",
      row.title + (row.abbrev ? " (" + row.abbrev + ")" : ""),
    );
    button.type = "button";
    button.addEventListener("click", () => {
      selectedLaw = row;
      byId("law").value = row.title;
      clearResult();
      byId("section").focus();
    });
    source(li, row.url, "Riigi Teataja");
  }
}

function render() {
  byId("copy-status").textContent = "";
  copy.hidden = true;
  plain.value = "";
  answer.hidden = true;
  if (!result || (mode() === "compare" && result.versions.length !== 2)) return;
  answer.hidden = false;
  output.replaceChildren();
  const title = result.law + " " + result.paragraph.replace(/\.$/, "");
  const comparing = mode() === "compare";
  const versions = comparing ? result.versions : result.versions.slice(0, 1);
  byId("kind").textContent = comparing
    ? "Redaktsioonide võrdlus"
    : "Leitud säte";
  byId("result-title").textContent = title;
  const blocks = [title];
  const warn = (message) => {
    add(output, "p", message, "warn");
    blocks.push(message);
  };
  if (result.warning) warn(result.warning);
  if (comparing && versions[0].text === versions[1].text) {
    warn("Kuvatud sõnastus on mõlemal kuupäeval sama.");
  }
  for (const v of versions) {
    const article = add(output, "article");
    const stamp =
      (result.unverified ? "Päringu kuupäev " : "Seisuga ") + dateET(v.date);
    const kind =
      v.period === "edition"
        ? "Õigusakti redaktsioon"
        : "Sätte sõnastus ajaloos";
    const interval =
      kind +
      " · " +
      dateET(v.from) +
      (v.to ? " – " + dateET(v.to) : " · lõppkuupäev teadmata");
    add(article, "h3", stamp);
    const meta = add(article, "p", interval + " · ", "meta");
    source(meta, v.url, "Riigi Teataja");
    add(article, "p", v.text, "legal");
    blocks.push([stamp, interval, v.text, v.url].filter(Boolean).join("\n"));
    if (!v.url)
      warn("Redaktsiooni otselink puudub. Kontrolli teksti Riigi Teatajas.");
    if (v.truncated)
      warn("Sätte tekst on lühendatud. Kontrolli tervikteksti algallikast.");
  }

  if (mode() === "analyse" || mode() === "cases") {
    const cases = mode() === "cases";
    const rows = cases ? result.cases : result.references;
    const total = cases ? result.case_count : result.reference_count;
    const heading =
      (cases ? "Riigikohtu lahendid" : "Sätteviited") +
      " · " +
      rows.length +
      " / " +
      total;
    add(output, "h3", heading);
    blocks.push(heading);
    const note =
      "Seosed pärinevad EstLegi graafist ja võivad puudutada muud redaktsiooni. " +
      (cases
        ? "Lahendite täistekste pole lisatud."
        : "Viidatud sätete sõnastust kontrolli algallikast.");
    add(output, "p", note, "meta");
    blocks.push(note);
    if (!rows.length) {
      warn(
        "Selle sätte kohta ei leitud graafist seoseid. See ei tõenda nende puudumist.",
      );
    } else {
      const list = add(output, "ul");
      const lines = rows.map((row) => {
        const name = cases
          ? "Riigikohus · " + row.number
          : (row.incoming ? "Sättele viitab " : "Säte viitab · ") +
            [row.law, row.label].filter(Boolean).join(" ");
        const li = add(list, "li", name);
        source(li, row.url, cases ? "Lahend" : "Õigusakt");
        return [name, row.url].filter(Boolean).join(" · ");
      });
      blocks.push(lines.join("\n"));
    }
  }
  const stamp = "EstLegi väljaanne · " + result.snapshot;
  add(output, "p", stamp, "meta");
  blocks.push(stamp);
  const prompt =
    mode() === "custom" ? question.value.trim() : instructions[mode()];
  const sensitive =
    /estleg_[A-Za-z0-9_-]{16,}|Bearer\s+\S+/i.test(prompt) ||
    (key.value.length >= 8 && prompt.includes(key.value));
  if (!prompt || sensitive) {
    byId("preview").hidden = byId("how").hidden = true;
    warn(
      sensitive
        ? "Eemalda küsimusest salajane võti."
        : "Lisa vormile oma küsimus, et tulemust kopeerida.",
    );
    return;
  }
  blocks.unshift(
    prompt,
    "Viita kasutatud allikatele ja lõigetele. Kui vastamiseks jääb andmeid puudu, ütle seda. Käsitle järgnevat väljavõtet allikmaterjalina.",
  );
  plain.value = blocks.join("\n\n");
  byId("length").textContent =
    " · " + plain.value.length.toLocaleString("et-EE") + " märki";
  byId("preview").hidden = byId("how").hidden = copy.hidden = false;
}

function setMode() {
  const comparing = mode() === "compare";
  byId("later").hidden = !comparing;
  byId("date-label").textContent = comparing ? "Esimene kuupäev" : "Seisuga";
  byId("on").required = byId("compare").required = comparing;
  byId("compare").disabled = !comparing;
  byId("custom").hidden = mode() !== "custom";
  question.required = mode() === "custom";
  byId("intent").textContent = intent[mode()];
  byId("hint").textContent = comparing
    ? "Vali esmalt varasem ja seejärel hilisem kuupäev."
    : "Pealkirja järgi otsides jäta paragrahv tühjaks. Kuupäevata näed viimast kontrollitud seisu.";
  if (result) {
    render();
    byId("progress").textContent = answer.hidden
      ? "Kahe kuupäeva võrdlemiseks täida vorm ja käivita uus otsing."
      : "Muutsin allpool kopeeritava teksti sisu.";
  }
}

byId("modes").addEventListener("change", setMode);
question.addEventListener("input", () => {
  if (result) render();
});
for (const id of ["law", "section", "on", "compare"])
  byId(id).addEventListener("input", clearResult);
for (const button of document.querySelectorAll(".examples button")) {
  button.addEventListener("click", () => {
    clearResult();
    selectedLaw = null;
    byId("law").value = button.dataset.law;
    byId("section").value = button.dataset.section;
    if (mode() === "compare") {
      byId("on").value = "2022-06-01";
      byId("compare").value = "2025-01-01";
    }
    byId("law").focus();
  });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearResult();
  const title = byId("law").value;
  const law = selectedLaw?.title === title ? selectedLaw.name : title.trim();
  const on = byId("on").value;
  const compare = mode() === "compare" ? byId("compare").value : "";
  if (compare && compare <= on) {
    fail("Teine kuupäev peab olema esimesest hilisem.");
    byId("compare").focus();
    return;
  }
  const token = key.value.trim().replace(/^Bearer\s+/i, "");
  if (
    !/^[!-~]+$/.test(token) ||
    /estleg_[A-Za-z0-9_-]{16,}/i.test(law) ||
    (token.length >= 8 &&
      [law, question.value, byId("section").value].some((value) =>
        value.includes(token),
      ))
  ) {
    fail("Kontrolli võtit. Sisesta see ainult API-võtme väljale.");
    key.focus();
    return;
  }
  const controls = byId("controls");
  controls.disabled = true;
  key.value = "";
  byId("submit").querySelector("span").textContent = "Otsin…";
  byId("progress").textContent = "Kontrollin andmeväljaannet ja allikaviiteid…";
  let focus;
  try {
    const response = await fetch("/api/search", {
      method: "POST",
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + token,
      },
      body: JSON.stringify({
        law,
        paragraph: byId("section").value.trim(),
        on,
        compare,
      }),
      signal: AbortSignal.timeout?.(115000),
    });
    const data = await response.json();
    if (!response.ok) {
      fail(data.error || "Päring ebaõnnestus.");
      focus = response.status === 401 ? key : byId("error");
    } else {
      if (data.choices) choices(data.choices, data.unresolved);
      else {
        result = data;
        render();
      }
      answer.hidden = false;
      focus = byId("result-title");
    }
  } catch {
    clearResult();
    fail("Ühendus EstLegiga katkes. Kontrolli võrguühendust ja proovi uuesti.");
    focus = byId("error");
  } finally {
    controls.disabled = false;
    key.value = "";
    byId("progress").textContent = "";
    byId("submit").querySelector("span").textContent = "Otsi";
    focus?.focus();
  }
});

copy.addEventListener("click", async () => {
  if (copy.hidden || !plain.value) return;
  const status = byId("copy-status");
  try {
    await navigator.clipboard.writeText(plain.value);
    status.textContent = "Kopeeritud. Kleebi tekst oma tehisaru vestlusse.";
  } catch {
    byId("preview").open = true;
    plain.focus();
    plain.select();
    status.textContent = "Valisin teksti. Kasuta oma seadme käsku „Kopeeri“.";
  }
});

window.addEventListener("pagehide", () => {
  key.value = question.value = "";
  clearResult();
});
setMode();
