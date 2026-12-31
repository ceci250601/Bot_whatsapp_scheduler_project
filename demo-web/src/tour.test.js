import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { TOUR_STEPS, TOUR_STORAGE_KEY, rememberTourDismissed, tourDismissed } from "./tour.js";

const mainSource = readFileSync(new URL("./main.js", import.meta.url), "utf8");
const securitySource = readFileSync(new URL("./security.js", import.meta.url), "utf8");

function tabIds() {
  const block = mainSource.match(/const TABS = \[([\s\S]*?)\];/);
  assert.ok(block, "TABS non trovato");
  return [...block[1].matchAll(/id: "([^"]+)"/g)].map((match) => match[1]);
}

function markupForTab(tab) {
  const tabs = tabIds()
    .map((id) => `<button data-tab="${id}"></button>`)
    .join("");
  if (tab === "chat") {
    const start = mainSource.indexOf('id="chat-panel"');
    const end = mainSource.indexOf('id="dash-panel"');
    assert.ok(start >= 0 && end > start, "markup Chat non trovato");
    return `${tabs}\n${mainSource.slice(start, end)}\n<button id="guide-btn"></button>`;
  }
  if (tab === "agenda") {
    const start = mainSource.indexOf("function renderAgenda");
    const end = mainSource.indexOf("function renderDashboard");
    return `${tabs}\n${mainSource.slice(start, end)}`;
  }
  if (tab === "slots") {
    const start = mainSource.indexOf('if (state.tab === "slots")');
    const end = mainSource.indexOf('if (state.tab === "services")');
    return `${tabs}\n${mainSource.slice(start, end)}`;
  }
  if (tab === "services") {
    const start = mainSource.indexOf('if (state.tab === "services")');
    const end = mainSource.indexOf('if (state.tab === "hours")');
    return `${tabs}\n${mainSource.slice(start, end)}`;
  }
  if (tab === "hours") {
    const start = mainSource.indexOf('if (state.tab === "hours")');
    const end = mainSource.indexOf("body.innerHTML = `<p class=\"hint\">${escapeHtml(privacyHint())}</p>");
    return `${tabs}\n${mainSource.slice(start, end)}`;
  }
  if (tab === "security") {
    return `${tabs}\n${securitySource}`;
  }
  return tabs;
}

function selectorExists(markup, selector) {
  if (selector.startsWith("#")) {
    const id = selector.slice(1);
    return markup.includes(`id="${id}"`) || markup.includes(`id='${id}'`);
  }
  if (selector.startsWith(".")) {
    const className = selector.slice(1);
    return markup.includes(className);
  }
  const tabMatch = selector.match(/^button\[data-tab="([^"]+)"\]$/);
  if (tabMatch) {
    return markup.includes(`data-tab="${tabMatch[1]}"`);
  }
  return markup.includes(selector);
}

test("every tour step points at markup that exists on its tab", () => {
  const ids = tabIds();
  assert.ok(TOUR_STEPS.length >= 8);
  for (const step of TOUR_STEPS) {
    assert.ok(ids.includes(step.tab), `${step.id} usa una scheda inesistente: ${step.tab}`);
    assert.equal(step.tab === "chats" || /conversazion/i.test(step.target), false);
    const markup = markupForTab(step.tab);
    assert.equal(
      selectorExists(markup, step.target),
      true,
      `${step.id}: ${step.target} non compare nella scheda ${step.tab}`,
    );
    assert.doesNotMatch(step.title + step.text, /na scheda|lliber|Conversazioni/);
  }
});

test("tour dismissal is remembered and does not store secrets", () => {
  const memory = new Map();
  const storage = {
    getItem: (key) => (memory.has(key) ? memory.get(key) : null),
    setItem: (key, value) => memory.set(key, String(value)),
  };
  assert.equal(tourDismissed(storage), false);
  rememberTourDismissed(storage);
  assert.equal(tourDismissed(storage), true);
  assert.equal(storage.getItem(TOUR_STORAGE_KEY), "1");
});
