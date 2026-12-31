export const TOUR_STORAGE_KEY = "studio-riflessologia-tour-dismissed";

export function welcomeTitle(firstName = "") {
  const name = String(firstName || "").trim();
  return name ? `Benvenuto/a ${name}` : "Benvenuto/a";
}

export function getTourSteps(userName = "") {
  return [
  {
    id: "welcome",
    tab: "chat",
    target: "#guide-btn",
    title: welcomeTitle(userName),
    text: "Questa guida ti mostra, un passo alla volta, dove si trovano le cose principali dello studio. Puoi andare avanti, tornare indietro o saltarla.",
  },
  {
    id: "chat-tab",
    tab: "chat",
    target: 'button[data-tab="chat"]',
    title: "Chat",
    text: "Nella scheda Chat vedi i messaggi della cliente e le risposte del bot.",
  },
  {
    id: "open-chat",
    tab: "chat",
    target: "#phone-input",
    title: "Aprire una chat",
    text: "Scrivi il numero della cliente e premi Apri chat. Se la cliente è già in elenco, puoi sceglierla dal menu.",
  },
  {
    id: "client-select",
    tab: "chat",
    target: "#client-select",
    title: "Scegliere la cliente",
    text: "Da questo menu passi da una cliente all'altra senza riscrivere il numero.",
  },
  {
    id: "composer",
    tab: "chat",
    target: "#text-input",
    title: "Scrivere al bot",
    text: "Qui scrivi come farebbe la cliente, per esempio ciao, e premi Invia. Il bot risponde nella chat.",
  },
  {
    id: "handover",
    tab: "chat",
    target: "#handover-toggle",
    title: "Parlare tu",
    text: "Con Passa a operatrice metti in pausa il bot e rispondi tu. Con Riprendi bot torna a rispondere da solo.",
  },
  {
    id: "clear-chat",
    tab: "chat",
    target: "#clear-chat",
    title: "Svuotare la chat",
    text: "Svuota chat cancella i messaggi di quella conversazione. Prima ti chiede conferma.",
  },
  {
    id: "agenda",
    tab: "agenda",
    target: "#new-appointment",
    title: "Agenda",
    text: "In Agenda studio vedi il mese e gli appuntamenti del giorno. Con Nuovo appuntamento ne inserisci uno a mano.",
  },
  {
    id: "reminders",
    tab: "agenda",
    target: "#send-reminders",
    title: "Promemoria",
    text: "Invia promemoria manda subito solo i messaggi già in scadenza. Ogni appuntamento ha anche il suo pulsante.",
  },
  {
    id: "slots",
    tab: "slots",
    target: "#slot-service",
    title: "Slot liberi",
    text: "Qui controlli gli orari ancora liberi per un servizio e un giorno.",
  },
  {
    id: "services",
    tab: "services",
    target: "#service-form",
    title: "Servizi",
    text: "Qui aggiungi, disattivi o elimini i trattamenti dello studio.",
  },
  {
    id: "hours",
    tab: "hours",
    target: "#save-hours",
    title: "Orari",
    text: "Qui imposti le fasce di apertura in formato 24 ore, per esempio 14:30, e poi salvi.",
  },
  {
    id: "security",
    tab: "security",
    target: 'button[data-tab="security"]',
    title: "Sicurezza",
    text: "In questa scheda leggi, in parole semplici, come sono protetti i dati e se i promemoria sono accesi.",
  },
  {
    id: "settings",
    tab: "settings",
    target: "#account-form",
    title: "Impostazioni",
    text: "Qui puoi aggiornare nome e cognome, oppure eliminare il tuo account.",
  },
  {
    id: "done",
    tab: "chat",
    target: "#guide-btn",
    title: "Guida sempre disponibile",
    text: "Hai visto le parti principali. Se ti serve di nuovo, premi Guida in alto.",
  },
];
}

export const TOUR_STEPS = getTourSteps();

export function tourDismissed(storage = globalThis.localStorage) {
  try {
    return storage?.getItem(TOUR_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function rememberTourDismissed(storage = globalThis.localStorage) {
  try {
    storage?.setItem(TOUR_STORAGE_KEY, "1");
  } catch {
    // La guida resta usabile anche se il browser blocca la memoria locale.
  }
}

export function firstTourStep(userName = "") {
  return getTourSteps(userName)[0];
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function nextFrame() {
  return new Promise((resolve) => {
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => resolve());
      return;
    }
    setTimeout(resolve, 16);
  });
}

async function waitForTarget(selector, attempts = 25) {
  for (let i = 0; i < attempts; i += 1) {
    const node = document.querySelector(selector);
    if (node) return node;
    await wait(40);
  }
  return document.querySelector(selector);
}

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

export function mountTour({ root, getTab, activateTab, userName = "" }) {
  const steps = getTourSteps(userName);
  const tourRoot = root.querySelector("#tour-root");
  const hole = root.querySelector("#tour-hole");
  const tooltip = root.querySelector("#tour-tooltip");
  const titleEl = root.querySelector("#tour-title");
  const textEl = root.querySelector("#tour-text");
  const counterEl = root.querySelector("#tour-counter");
  const prevBtn = root.querySelector("#tour-prev");
  const skipBtn = root.querySelector("#tour-skip");
  const nextBtn = root.querySelector("#tour-next");
  const closeBtn = root.querySelector("#tour-close");
  const guideBtn = root.querySelector("#guide-btn");

  let stepIndex = 0;
  let open = false;
  let placeToken = 0;

  function currentStep() {
    return steps[stepIndex];
  }

  function clearHighlight() {
    document.querySelectorAll(".tour-target").forEach((node) => node.classList.remove("tour-target"));
  }

  function hideOverlay() {
    tourRoot.hidden = true;
    hole.hidden = true;
  }

  function applyStepText(step, index) {
    titleEl.textContent = step.title;
    textEl.textContent = step.text;
    counterEl.textContent = `${index + 1} / ${steps.length}`;
    prevBtn.disabled = index === 0;
    nextBtn.textContent = index === steps.length - 1 ? "Fine" : "Avanti";
  }

  function resetTourUi() {
    stepIndex = 0;
    clearHighlight();
    hideOverlay();
    applyStepText(steps[0], 0);
    tooltip.style.top = "";
    tooltip.style.left = "";
    hole.style.top = "";
    hole.style.left = "";
    hole.style.width = "";
    hole.style.height = "";
  }

  function place() {
    const step = currentStep();
    const target = step ? document.querySelector(step.target) : null;
    const margin = 12;
    const tipWidth = Math.min(360, window.innerWidth - margin * 2);
    tooltip.style.width = `${tipWidth}px`;

    const shade = document.querySelector("#tour-shade");
    if (!target) {
      hole.hidden = true;
      if (shade) shade.hidden = false;
      tooltip.style.left = `${Math.max(margin, (window.innerWidth - tipWidth) / 2)}px`;
      tooltip.style.top = `${Math.max(margin, window.innerHeight - tooltip.offsetHeight - 20)}px`;
      return;
    }
    if (shade) shade.hidden = true;

    target.classList.add("tour-target");
    const rect = target.getBoundingClientRect();
    const pad = 6;
    hole.hidden = false;
    hole.style.top = `${Math.max(0, rect.top - pad)}px`;
    hole.style.left = `${Math.max(0, rect.left - pad)}px`;
    hole.style.width = `${Math.min(window.innerWidth, rect.width + pad * 2)}px`;
    hole.style.height = `${rect.height + pad * 2}px`;

    const tipHeight = tooltip.offsetHeight || 180;
    let top = rect.bottom + 12;
    if (top + tipHeight > window.innerHeight - margin) {
      top = rect.top - tipHeight - 12;
    }
    const overlapsTarget = (candidate) =>
      candidate < rect.bottom + 8 && candidate + tipHeight > rect.top - 8;
    if (top < margin || overlapsTarget(top)) {
      const below = rect.bottom + 12;
      const above = rect.top - tipHeight - 12;
      if (below + tipHeight <= window.innerHeight - margin) top = below;
      else if (above >= margin) top = above;
      else top = clamp(window.innerHeight - tipHeight - margin, margin, window.innerHeight - tipHeight - margin);
    }
    let left = rect.left;
    left = clamp(left, margin, window.innerWidth - tipWidth - margin);
    tooltip.style.top = `${top}px`;
    tooltip.style.left = `${left}px`;
  }

  async function showStep(index) {
    const token = ++placeToken;
    stepIndex = index;
    const step = currentStep();
    if (!step) return;

    const tabChanged = Boolean(step.tab && getTab() !== step.tab);
    const mustReveal = tourRoot.hidden || tabChanged;
    if (mustReveal) hideOverlay();
    clearHighlight();

    if (tabChanged) {
      await activateTab(step.tab);
    }
    if (token !== placeToken || !open) return;

    const target = await waitForTarget(step.target);
    if (token !== placeToken || !open) return;

    applyStepText(step, stepIndex);
    if (target) {
      target.scrollIntoView({ block: "center", inline: "nearest", behavior: "auto" });
    }
    await nextFrame();
    await nextFrame();
    if (token !== placeToken || !open) return;

    place();
    tourRoot.hidden = false;
  }

  function closeTour({ remember = true } = {}) {
    open = false;
    placeToken += 1;
    resetTourUi();
    if (remember) rememberTourDismissed();
  }

  async function startTour() {
    open = true;
    resetTourUi();
    await showStep(0);
  }

  guideBtn?.addEventListener("click", () => {
    startTour();
  });
  closeBtn?.addEventListener("click", () => closeTour());
  skipBtn?.addEventListener("click", () => closeTour());
  prevBtn?.addEventListener("click", () => {
    if (stepIndex > 0) showStep(stepIndex - 1);
  });
  nextBtn?.addEventListener("click", () => {
    if (stepIndex >= steps.length - 1) {
      closeTour();
      return;
    }
    showStep(stepIndex + 1);
  });
  document.addEventListener("keydown", (event) => {
    if (!open) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeTour();
    }
  });
  window.addEventListener("resize", () => {
    if (open && !tourRoot.hidden) place();
  });
  window.addEventListener(
    "scroll",
    () => {
      if (open && !tourRoot.hidden) place();
    },
    true,
  );

  return {
    startTour,
    closeTour,
    isOpen: () => open,
    currentIndex: () => stepIndex,
  };
}
