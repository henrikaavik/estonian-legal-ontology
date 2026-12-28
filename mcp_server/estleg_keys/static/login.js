"use strict";
const message = document.getElementById("message");
const retry = document.getElementById("retry");
const target = document.getElementById("google");
retry.onclick = () => location.reload();
function fail(text) {
  target.replaceChildren();
  message.textContent = text;
  message.className = "error";
  retry.hidden = false;
}
async function signIn({ credential }) {
  target.hidden = true;
  message.textContent = "Kontrollin kontot…";
  try {
    const response = await fetch("/auth/google", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential }),
    });
    if (response.ok) location.replace("/");
    else fail((await response.json()).error);
  } catch {
    fail("Sisselogimine ebaõnnestus. Proovi uuesti.");
  }
}
async function start() {
  const data = await fetch("/auth/challenge").then((r) => r.json());
  if (!data.client)
    return fail(data.error || "Sisselogimine pole praegu saadaval.");
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client?hl=et";
  script.onerror = () => fail("Google’i sisselogimist ei saanud laadida.");
  script.onload = () => {
    google.accounts.id.initialize({
      client_id: data.client,
      callback: signIn,
      nonce: data.nonce,
      auto_select: false,
    });
    google.accounts.id.renderButton(target, {
      type: "standard",
      size: "large",
      shape: "rectangular",
      text: "signin_with",
      theme: "outline",
      locale: "et",
      width: Math.min(320, target.clientWidth),
    });
    message.textContent = "";
  };
  document.head.append(script);
}
start().catch(() => fail("Sisselogimine pole praegu saadaval."));
