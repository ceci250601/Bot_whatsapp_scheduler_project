import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { securityCards, securityPanelHtml } from "./security.js";

const mainSource = readFileSync(new URL("./main.js", import.meta.url), "utf8");

function tabs() {
  const block = mainSource.match(/const TABS = \[([\s\S]*?)\];/);
  assert.ok(block, "TABS non trovato");
  return [...block[1].matchAll(/\{ id: "([^"]+)", label: "([^"]+)" \}/g)].map((match) => ({
    id: match[1],
    label: match[2],
  }));
}

function tabById(id) {
  const tab = tabs().find((item) => item.id === id);
  assert.ok(tab, `scheda non trovata per id: ${id}`);
  return tab;
}

function tabByLabel(label) {
  const tab = tabs().find((item) => item.label === label);
  assert.ok(tab, `scheda non trovata per titolo: ${label}`);
  return tab;
}

function cardByTitle(cards, title) {
  const card = cards.find((item) => item.title === title);
  assert.ok(card, `riquadro sicurezza non trovato: ${title}`);
  return card;
}

test("every dashboard tab has a renderer that exists", () => {
  const items = tabs();
  assert.ok(items.length >= 1, "nessuna scheda definita");
  assert.match(mainSource, /function renderDashboard\(/);

  const renderers = {
    agenda: /function renderAgenda\(/,
    contacts: /function renderContacts\(/,
    security: /function renderSecurity\(body\)/,
    settings: /function renderSettings\(body\)/,
  };

  for (const tab of items) {
    assert.ok(tab.id, "scheda senza id");
    assert.ok(tab.label, `scheda ${tab.id} senza titolo`);
    assert.equal(tabById(tab.id).label, tab.label);
    assert.equal(tabByLabel(tab.label).id, tab.id);

    if (tab.id === "chat") {
      assert.match(mainSource, /id="chat-panel"/);
      continue;
    }

    assert.match(mainSource, new RegExp(`state\\.tab === "${tab.id}"`));
    if (renderers[tab.id]) {
      assert.match(mainSource, renderers[tab.id]);
    }
  }

  assert.equal(tabByLabel("Rubrica").id, "contacts");
  assert.equal(tabById("security").label, "Sicurezza");
  assert.match(mainSource, /renderSecurity\(body\)/);
  assert.match(mainSource, /renderContacts\(body\)/);
  assert.match(mainSource, /renderSettings\(body\)/);
});

test("security tab renders plain status cards without throwing", () => {
  const html = securityPanelHtml({
    privacy_minimal_db: true,
    reminders_enabled: true,
    reminder_hours_before: 20,
    whatsapp_mode: "demo",
    insecure_defaults: true,
  });
  assert.match(html, /Rubrica e contatti/);
  assert.match(html, /Privacy dei dati/);
  assert.match(html, /Promemoria/);
  assert.match(html, /Collegamento WhatsApp/);
  assert.match(html, /Backup/);
  assert.match(html, /Cliente #A3F9/);
  assert.doesNotMatch(html, /POSTGRES_PASSWORD|docker compose|gunicorn/);

  const open = securityCards({
    privacy_minimal_db: false,
    reminders_enabled: false,
    whatsapp_mode: "cloud_api",
    insecure_defaults: false,
  });
  assert.equal(cardByTitle(open, "Privacy dei dati").status, "Disattivata");
  assert.equal(cardByTitle(open, "Promemoria").status, "Spenti");
  assert.equal(cardByTitle(open, "Collegamento WhatsApp").status, "Ufficiale");
  assert.equal(cardByTitle(open, "File .env e chiavi").status, "Sicuro");
});
