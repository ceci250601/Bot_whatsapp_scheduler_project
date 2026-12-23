import "./styles.css";
import { api } from "./api.js";

const WEEKDAYS = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"];
const PRESET_PHONES = [
  { phone: "393331110001", name: "Maria Rossi" },
  { phone: "393332220002", name: "Luca Bianchi" },
  { phone: "393333330003", name: "Giulia Verdi" },
];

const state = {
  settings: null,
  phone: PRESET_PHONES[0].phone,
  profileName: PRESET_PHONES[0].name,
  messages: [],
  conversations: [],
  appointments: [],
  services: [],
  hours: [],
  slots: [],
  tab: "agenda",
  day: new Date().toISOString().slice(0, 10),
  slotServiceId: null,
  handover: false,
  error: "",
};

function el(html) {
  const template = document.createElement("template");
  template.innerHTML = html.trim();
  return template.content.firstElementChild;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatWhen(iso) {
  const date = new Date(iso);
  return new Intl.DateTimeFormat("it-IT", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Europe/Rome",
  }).format(date);
}

function formatTime(iso) {
  return new Intl.DateTimeFormat("it-IT", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Europe/Rome",
  }).format(new Date(iso));
}

async function refreshChat() {
  const session = await api.session(state.phone);
  state.lookupId = session.lookup_id;
  state.displayCode = session.display_code;
  state.messages = await api.messages(state.phone);
  const conversations = await api.conversations();
  state.conversations = conversations;
  state.handover = Boolean(session.handover_active);
}

async function refreshDashboard() {
  const [appointments, services, hours, conversations] = await Promise.all([
    api.appointments({ status: "confirmed", day: state.tab === "agenda" ? state.day : undefined }),
    api.services(),
    api.hours(),
    api.conversations(),
  ]);
  state.appointments = appointments.filter((item) => (state.tab === "agenda" ? true : item.status === "confirmed"));
  if (state.tab === "agenda") {
    state.appointments = appointments.filter((item) => item.start_at.slice(0, 10) === state.day || sameRomeDay(item.start_at, state.day));
  }
  state.services = services;
  state.hours = hours;
  state.conversations = conversations;
  if (!state.slotServiceId && services[0]) state.slotServiceId = services[0].id;
  if (state.tab === "slots" && state.slotServiceId) {
    state.slots = await api.slots(state.slotServiceId, state.day);
  }
}

function sameRomeDay(iso, day) {
  const formatted = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Rome",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(iso));
  return formatted === day;
}

function renderChat() {
  const chat = document.querySelector("#chat");
  if (!chat) return;
  if (!state.messages.length) {
    chat.innerHTML = `<p class="empty">Scrivi «ciao» per aprire il menu del bot.</p>`;
    return;
  }
  chat.innerHTML = "";
  for (const message of state.messages) {
    const outbound = message.direction === "outbound";
    const bubble = el(`<div class="bubble ${outbound ? "out" : "in"} ${message.sender === "operator" ? "operator" : ""}"></div>`);
    bubble.append(document.createTextNode(message.body || ""));
    const payload = message.payload || {};
    if (outbound && payload.kind === "buttons") {
      const box = el(`<div class="quick-replies"></div>`);
      for (const button of payload.buttons || []) {
        const btn = el(`<button type="button">${escapeHtml(button.title)}</button>`);
        btn.addEventListener("click", () => sendInteractive(button.id, button.title));
        box.append(btn);
      }
      bubble.append(box);
    }
    if (outbound && payload.kind === "list") {
      const box = el(`<div class="list-box"></div>`);
      for (const section of payload.sections || []) {
        for (const row of section.rows || []) {
          const btn = el(`<button type="button"><strong>${escapeHtml(row.title)}</strong>${row.description ? `<small>${escapeHtml(row.description)}</small>` : ""}</button>`);
          btn.addEventListener("click", () => sendInteractive(row.id, row.title));
          box.append(btn);
        }
      }
      bubble.append(box);
    }
    bubble.append(el(`<span class="meta">${formatTime(message.created_at)}${message.sender === "operator" ? " · operatrice" : ""}</span>`));
    chat.append(bubble);
  }
  chat.scrollTop = chat.scrollHeight;
}

function renderDashboard() {
  const body = document.querySelector("#dash-body");
  if (!body) return;
  if (state.tab === "agenda") {
    body.innerHTML = `
      <div class="dash-toolbar">
        <input id="agenda-day" type="date" value="${state.day}" />
        <button class="ghost" id="reload-agenda" type="button">Aggiorna</button>
      </div>
      <div class="cards" id="agenda-list"></div>
    `;
    body.querySelector("#agenda-day").addEventListener("change", async (event) => {
      state.day = event.target.value;
      await loadAll();
    });
    body.querySelector("#reload-agenda").addEventListener("click", loadAll);
    const list = body.querySelector("#agenda-list");
    const rows = state.appointments.filter((item) => item.status === "confirmed");
    if (!rows.length) {
      list.innerHTML = `<p class="empty">Nessun appuntamento in questa data.</p>`;
    }
    for (const item of rows) {
      const card = el(`
        <article class="item">
          <div>
            <h3>${escapeHtml(item.client_name || item.display_code)} · ${escapeHtml(item.service_name)}</h3>
            <p>${formatWhen(item.start_at)} · ${escapeHtml(item.display_code || item.phone)}</p>
          </div>
          <button class="danger" type="button">Annulla</button>
        </article>
      `);
      card.querySelector("button").addEventListener("click", async () => {
        await api.cancelAppointment(item.id);
        await loadAll();
      });
      list.append(card);
    }
    return;
  }

  if (state.tab === "slots") {
    body.innerHTML = `
      <div class="dash-toolbar">
        <select id="slot-service"></select>
        <input id="slot-day" type="date" value="${state.day}" />
      </div>
      <div class="cards" id="slot-list"></div>
    `;
    const select = body.querySelector("#slot-service");
    for (const service of state.services.filter((item) => item.active)) {
      select.append(el(`<option value="${service.id}" ${service.id === state.slotServiceId ? "selected" : ""}>${escapeHtml(service.name)} (${service.duration_minutes} min)</option>`));
    }
    select.addEventListener("change", async (event) => {
      state.slotServiceId = Number(event.target.value);
      await loadAll();
    });
    body.querySelector("#slot-day").addEventListener("change", async (event) => {
      state.day = event.target.value;
      await loadAll();
    });
    const list = body.querySelector("#slot-list");
    if (!state.slots.length) {
      list.innerHTML = `<p class="empty">Nessuno slot libero per questo giorno.</p>`;
    } else {
      list.innerHTML = state.slots.map((slot) => `<article class="item"><div><h3>${escapeHtml(slot.label)}</h3><p>Disponibile</p></div><span class="badge">libero</span></article>`).join("");
    }
    return;
  }

  if (state.tab === "services") {
    body.innerHTML = `<div class="cards" id="service-list"></div>`;
    const list = body.querySelector("#service-list");
    for (const service of state.services) {
      const card = el(`
        <article class="item">
          <div>
            <h3>${escapeHtml(service.name)}</h3>
            <p>${service.duration_minutes} minuti · ${escapeHtml(service.description || "")}</p>
          </div>
          <button class="ghost" type="button">${service.active ? "Disattiva" : "Attiva"}</button>
        </article>
      `);
      card.querySelector("button").addEventListener("click", async () => {
        await api.updateService(service.id, { ...service, active: !service.active });
        await loadAll();
      });
      list.append(card);
    }
    return;
  }

  if (state.tab === "hours") {
    body.innerHTML = `
      <p class="empty">Gli orari guidano il calcolo degli slot. Salva per applicarli al bot.</p>
      <div class="hours-grid" id="hours-list"></div>
      <div class="dash-toolbar" style="margin-top:12px">
        <button class="ghost" id="add-hour" type="button">Aggiungi fascia</button>
        <button class="primary" id="save-hours" type="button">Salva orari</button>
      </div>
    `;
    const list = body.querySelector("#hours-list");
    const draft = state.hours.map((item) => ({ ...item }));
    const draw = () => {
      list.innerHTML = "";
      draft.forEach((item, index) => {
        const row = el(`
          <div class="hour-row">
            <select>${WEEKDAYS.map((label, weekday) => `<option value="${weekday}" ${weekday === item.weekday ? "selected" : ""}>${label}</option>`).join("")}</select>
            <input type="time" value="${String(item.start_time).slice(0, 5)}" />
            <input type="time" value="${String(item.end_time).slice(0, 5)}" />
            <button class="danger" type="button">Rimuovi</button>
          </div>
        `);
        const [weekday, start, end] = row.querySelectorAll("select, input");
        weekday.addEventListener("change", () => { draft[index].weekday = Number(weekday.value); });
        start.addEventListener("change", () => { draft[index].start_time = start.value; });
        end.addEventListener("change", () => { draft[index].end_time = end.value; });
        row.querySelector("button").addEventListener("click", () => {
          draft.splice(index, 1);
          draw();
        });
        list.append(row);
      });
    };
    draw();
    body.querySelector("#add-hour").addEventListener("click", () => {
      draft.push({ weekday: 0, start_time: "09:00", end_time: "13:00" });
      draw();
    });
    body.querySelector("#save-hours").addEventListener("click", async () => {
      await api.saveHours(draft.map((item) => ({
        weekday: item.weekday,
        start_time: String(item.start_time).slice(0, 5),
        end_time: String(item.end_time).slice(0, 5),
      })));
      await loadAll();
    });
    return;
  }

  body.innerHTML = `<div class="cards" id="conversation-list"></div>`;
  const list = body.querySelector("#conversation-list");
  if (!state.conversations.length) {
    list.innerHTML = `<p class="empty">Nessuna conversazione ancora. Usa il simulatore a sinistra.</p>`;
  }
  for (const item of state.conversations) {
    const card = el(`
      <article class="item">
        <div>
          <h3>${escapeHtml(item.client_name || item.display_code || item.phone)}</h3>
          <p>${escapeHtml(item.display_code || item.phone)} · ${escapeHtml(item.last_message || "Nessun messaggio")}</p>
        </div>
        <div>
          <span class="badge ${item.handover_active ? "warn" : ""}">${item.handover_active ? "Operatrice" : "Bot attivo"}</span>
          <button class="ghost" type="button">${item.handover_active ? "Riprendi bot" : "Passa a operatrice"}</button>
        </div>
      </article>
    `);
    card.querySelector("button").addEventListener("click", async () => {
      await api.handover(item.lookup_id || item.phone, !item.handover_active);
      if ((item.lookup_id || item.phone) === state.lookupId) await refreshChat();
      await loadAll();
    });
    card.addEventListener("dblclick", async () => {
      if (state.settings?.privacy_minimal_db) return;
      state.phone = item.lookup_id || item.phone;
      document.querySelector("#phone-input").value = state.phone;
      await refreshChat();
      renderChat();
      renderHandoverUi();
    });
    list.append(card);
  }
}

function renderHandoverUi() {
  const banner = document.querySelector("#handover-banner");
  const operatorBox = document.querySelector("#operator-box");
  if (!banner || !operatorBox) return;
  banner.hidden = !state.handover;
  operatorBox.hidden = !state.handover;
  const chat = document.querySelector("#chat");
  if (chat) chat.scrollTop = chat.scrollHeight;
}

async function sendText(text) {
  state.error = "";
  try {
    await api.inbound({ phone: state.phone, text, profile_name: state.profileName });
    await refreshChat();
    renderChat();
    renderHandoverUi();
    await refreshDashboard();
    renderDashboard();
  } catch (error) {
    state.error = error.message;
    showError();
  }
}

async function sendInteractive(id, title) {
  state.error = "";
  try {
    await api.inbound({
      phone: state.phone,
      interactive_id: id,
      interactive_title: title,
      profile_name: state.profileName,
    });
    await refreshChat();
    renderChat();
    renderHandoverUi();
    await refreshDashboard();
    renderDashboard();
  } catch (error) {
    state.error = error.message;
    showError();
  }
}

function showError() {
  const node = document.querySelector("#error");
  if (node) node.textContent = state.error || "";
}

async function loadAll() {
  try {
    await refreshChat();
    await refreshDashboard();
    renderChat();
    renderDashboard();
    renderHandoverUi();
    showError();
  } catch (error) {
    state.error = error.message;
    showError();
  }
}

function mount() {
  const root = document.querySelector("#app");
  root.innerHTML = `
    <div class="app-shell">
      <header class="topbar">
        <div class="brand">
          <h1>Studio di Riflessologia</h1>
          <p>Demo del bot WhatsApp per prenotare, spostare e annullare gli appuntamenti.</p>
        </div>
        <div class="mode-pill" id="mode-pill">Caricamento…</div>
      </header>
      <main class="layout">
        <section class="panel phone">
          <div class="phone-screen">
            <div class="wa-header">
              <strong>Assistente studio</strong>
              <span>Simulatore chat WhatsApp · nessun account Meta richiesto</span>
            </div>
            <div class="sim-controls">
              <input id="phone-input" value="${state.phone}" />
              <button class="ghost" id="open-chat" type="button">Apri chat</button>
            </div>
            <div class="sim-controls">
              <select id="preset-phone">
                ${PRESET_PHONES.map((item) => `<option value="${item.phone}">${item.name} · ${item.phone}</option>`).join("")}
              </select>
              <button class="ghost" id="start-menu" type="button">Menu</button>
            </div>
            <p class="error" id="error" style="padding:0 12px"></p>
            <p class="badge warn" id="handover-banner" hidden style="margin:8px 12px">Bot in pausa: sta rispondendo l'operatrice.</p>
            <div class="chat" id="chat"></div>
            <form class="composer" id="composer">
              <input id="text-input" placeholder="Scrivi un messaggio" autocomplete="off" />
              <button class="primary" type="submit">Invia</button>
            </form>
            <form class="operator-box" id="operator-box" hidden>
              <input id="operator-input" placeholder="Risposta manuale dell'operatrice" autocomplete="off" />
              <button class="primary" type="submit">Invia come operatrice</button>
            </form>
          </div>
        </section>
        <section class="panel dashboard">
          <div class="tabs">
            <button data-tab="agenda" class="active" type="button">Agenda studio</button>
            <button data-tab="slots" type="button">Slot liberi</button>
            <button data-tab="services" type="button">Servizi</button>
            <button data-tab="hours" type="button">Orari</button>
            <button data-tab="chats" type="button">Conversazioni</button>
          </div>
          <div class="dash-body" id="dash-body"></div>
        </section>
      </main>
    </div>
  `;

  root.querySelector("#preset-phone").addEventListener("change", async (event) => {
    const preset = PRESET_PHONES.find((item) => item.phone === event.target.value);
    state.phone = preset.phone;
    state.profileName = preset.name;
    root.querySelector("#phone-input").value = preset.phone;
    await loadAll();
  });
  root.querySelector("#open-chat").addEventListener("click", async () => {
    state.phone = root.querySelector("#phone-input").value.trim();
    await loadAll();
  });
  root.querySelector("#start-menu").addEventListener("click", () => sendText("menu"));
  root.querySelector("#composer").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = root.querySelector("#text-input");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    await sendText(text);
  });
  root.querySelector("#operator-box").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = root.querySelector("#operator-input");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    await api.operator(state.phone, text);
    await loadAll();
  });
  root.querySelectorAll(".tabs button").forEach((button) => {
    button.addEventListener("click", async () => {
      state.tab = button.dataset.tab;
      root.querySelectorAll(".tabs button").forEach((item) => item.classList.toggle("active", item === button));
      await loadAll();
    });
  });
}

async function boot() {
  mount();
  try {
    state.settings = await api.settings();
    const modeLabels = {
      demo: "Modalità demo · fuso Europe/Rome",
      twilio_sandbox: "Modalità Twilio Sandbox · telefono reale",
      cloud_api: "Modalità Cloud API · messaggi reali",
    };
    document.querySelector("#mode-pill").textContent =
      modeLabels[state.settings.whatsapp_mode] || `Modalità ${state.settings.whatsapp_mode}`;
    document.querySelector(".brand h1").textContent = state.settings.studio_name;
  } catch (error) {
    state.error = "Backend non raggiungibile. Avvia lo stack con Docker Compose.";
    showError();
  }
  await loadAll();
}

boot();
