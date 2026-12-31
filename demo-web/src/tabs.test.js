import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { securityCards, securityPanelHtml } from "./security.js";

const mainSource = readFileSync(new URL("./main.js", import.meta.url), "utf8");

function tabIds() {
  const block = mainSource.match(/const TABS = \[([\s\S]*?)\];/);
  assert.ok(block, "TABS non trovato");
  return [...block[1].matchAll(/id: "([^"]+)"/g)].map((match) => match[1]);
}

test("every dashboard tab has a renderer that exists", () => {
  const ids = tabIds();
  assert.deepEqual(ids, ["chat", "agenda", "slots", "services", "hours", "chats", "security"]);
  assert.match(mainSource, /function renderDashboard\(/);
  for (const id of ids) {
    if (id === "chat" || id === "chats") continue;
    assert.match(mainSource, new RegExp(`state\\.tab === "${id}"`));
  }
  assert.match(mainSource, /conversation-list/);
  assert.match(mainSource, /renderSecurity\(body\)/);
  assert.match(mainSource, /function renderSecurity\(body\)/);
  assert.match(mainSource, /function renderAgenda\(/);
});

test("security tab renders plain status cards without throwing", () => {
  const html = securityPanelHtml({
    privacy_minimal_db: true,
    reminders_enabled: true,
    reminder_hours_before: 20,
    whatsapp_mode: "demo",
    insecure_defaults: true,
  });
  assert.match(html, /I dati delle clienti/);
  assert.match(html, /Promemoria/);
  assert.match(html, /Collegamento WhatsApp/);
  assert.match(html, /Password e chiavi/);
  assert.match(html, /Backup/);
  assert.match(html, /Cliente #A3F9/);
  assert.match(html, /Configurazione di prova/);
  assert.doesNotMatch(html, /POSTGRES_PASSWORD|docker compose|PRIVACY_MINIMAL_DB|gunicorn/);

  const open = securityCards({
    privacy_minimal_db: false,
    reminders_enabled: false,
    whatsapp_mode: "cloud_api",
    insecure_defaults: false,
  });
  assert.equal(open[0].status, "Visibili");
  assert.equal(open[1].status, "Spenti");
  assert.equal(open[2].status, "Ufficiale");
  assert.equal(open[3].text, "Tutto a posto.");
});
