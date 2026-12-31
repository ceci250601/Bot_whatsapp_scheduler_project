import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  TOUR_STEPS,
  TOUR_STORAGE_KEY,
  firstTourStep,
  mountTour,
  rememberTourDismissed,
  tourDismissed,
  welcomeTitle,
} from "./tour.js";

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
  if (tab === "settings") {
    const start = mainSource.indexOf("function renderSettings");
    return `${tabs}\n${mainSource.slice(start)}`;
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

test("welcome step uses first name only and falls back without a name", () => {
  assert.equal(welcomeTitle("Giulia"), "Benvenuto/a Giulia");
  assert.equal(welcomeTitle("  Anna  "), "Benvenuto/a Anna");
  assert.equal(welcomeTitle(""), "Benvenuto/a");
  assert.equal(welcomeTitle("<b>Luca</b>"), "Benvenuto/a <b>Luca</b>");
  assert.equal(firstTourStep("Giulia").title, "Benvenuto/a Giulia");
  assert.equal(firstTourStep().title, "Benvenuto/a");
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

function fakeNode(id = "") {
  const node = {
    id,
    hidden: false,
    textContent: "",
    disabled: false,
    dataset: {},
    style: {},
    classList: {
      values: new Set(),
      add(name) { this.values.add(name); },
      remove(name) { this.values.delete(name); },
      contains(name) { return this.values.has(name); },
    },
    listeners: {},
    addEventListener(type, handler) {
      this.listeners[type] = handler;
    },
    getBoundingClientRect() {
      return { top: 40, left: 40, bottom: 80, right: 160, width: 120, height: 40 };
    },
    scrollIntoView() {},
    querySelector(selector) {
      return this.children?.[selector] || null;
    },
  };
  Object.defineProperty(node, "offsetHeight", { get: () => 160 });
  return node;
}

test("reopening the guide resets to the first step before showing it", async () => {
  const nodes = {
    "#tour-root": fakeNode("tour-root"),
    "#tour-hole": fakeNode("tour-hole"),
    "#tour-tooltip": fakeNode("tour-tooltip"),
    "#tour-title": fakeNode("tour-title"),
    "#tour-text": fakeNode("tour-text"),
    "#tour-counter": fakeNode("tour-counter"),
    "#tour-prev": fakeNode("tour-prev"),
    "#tour-skip": fakeNode("tour-skip"),
    "#tour-next": fakeNode("tour-next"),
    "#tour-close": fakeNode("tour-close"),
    "#guide-btn": fakeNode("guide-btn"),
    "#tour-shade": fakeNode("tour-shade"),
  };
  nodes["#tour-root"].hidden = true;
  nodes["#tour-hole"].hidden = true;

  const root = {
    querySelector(selector) {
      return nodes[selector] || null;
    },
  };

  const previous = {
    document: globalThis.document,
    window: globalThis.window,
    localStorage: globalThis.localStorage,
  };
  const memory = new Map();
  globalThis.localStorage = {
    getItem: (key) => (memory.has(key) ? memory.get(key) : null),
    setItem: (key, value) => memory.set(key, String(value)),
  };
  globalThis.window = {
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener() {},
  };
  globalThis.document = {
    querySelector(selector) {
      if (nodes[selector]) return nodes[selector];
      if (selector === firstTourStep().target || selector === "#guide-btn") return nodes["#guide-btn"];
      if (selector.startsWith("#") || selector.startsWith("button") || selector.startsWith(".")) return fakeNode(selector);
      return null;
    },
    querySelectorAll() {
      return [];
    },
    addEventListener() {},
  };
  globalThis.requestAnimationFrame = (callback) => {
    callback();
    return 1;
  };

  let tab = "agenda";
  const tour = mountTour({
    root,
    getTab: () => tab,
    activateTab: async (next) => {
      tab = next;
    },
  });

  await tour.startTour();
  nodes["#tour-next"].listeners.click();
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(nodes["#tour-title"].textContent, TOUR_STEPS[1].title);

  tour.closeTour();
  assert.equal(tour.currentIndex(), 0);
  assert.equal(nodes["#tour-root"].hidden, true);
  assert.equal(nodes["#tour-title"].textContent, firstTourStep().title);
  assert.equal(nodes["#tour-counter"].textContent, `1 / ${TOUR_STEPS.length}`);

  tab = "agenda";
  const reopen = tour.startTour();
  assert.equal(nodes["#tour-root"].hidden, true);
  assert.equal(nodes["#tour-title"].textContent, firstTourStep().title);
  assert.equal(tour.currentIndex(), 0);
  await reopen;
  assert.equal(tab, "chat");
  assert.equal(nodes["#tour-root"].hidden, false);
  assert.equal(nodes["#tour-title"].textContent, firstTourStep().title);
  assert.equal(nodes["#tour-counter"].textContent, `1 / ${TOUR_STEPS.length}`);

  globalThis.document = previous.document;
  globalThis.window = previous.window;
  globalThis.localStorage = previous.localStorage;
});
