import "./styles.css";
import { api, clearSession } from "./api.js";
import { bindTime24, isTime24, normalizeTime24, readTime24, time24FieldHtml } from "./time24.js";
import { securityPanelHtml } from "./security.js";
import { mountTour, tourDismissed, getTourSteps } from "./tour.js";

const WEEKDAYS = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"];
const WEEKDAYS_SHORT = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"];
const MONTHS = [
  "Gennaio",
  "Febbraio",
  "Marzo",
  "Aprile",
  "Maggio",
  "Giugno",
  "Luglio",
  "Agosto",
  "Settembre",
  "Ottobre",
  "Novembre",
  "Dicembre",
];
const TABS = [
  { id: "chat", label: "Chat" },
  { id: "contacts", label: "Rubrica" },
  { id: "agenda", label: "Agenda studio" },
  { id: "slots", label: "Slot liberi" },
  { id: "services", label: "Servizi" },
  { id: "hours", label: "Orari" },
  { id: "security", label: "Sicurezza" },
  { id: "settings", label: "Impostazioni" },
];

function romeToday() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Rome",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function monthKey(day) {
  return String(day).slice(0, 7);
}

const today = romeToday();
let tourController = null;

const VALID_TABS = new Set(TABS.map((tab) => tab.id));
const savedTab = localStorage.getItem("webapp_active_tab");

const state = {
  settings: null,
  phone: "",
  profileName: "",
  contacts: [],
  messages: [],
  conversations: [],
  appointments: [],
  monthAppointments: [],
  services: [],
  hours: [],
  slots: [],
  tab: VALID_TABS.has(savedTab) ? savedTab : "chat",
  day: today,
  calendarMonth: monthKey(today),
  selectedDay: today,
  slotServiceId: null,
  handover: false,
  user: null,
  error: "",
  reminderNotice: "",
  agendaNotice: "",
  appointmentForm: null,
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

const TIME_FORMAT_24H = {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  hourCycle: "h23",
  timeZone: "Europe/Rome",
};

function formatWhen(iso) {
  const date = new Date(iso);
  return new Intl.DateTimeFormat("it-IT", {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...TIME_FORMAT_24H,
  }).format(date);
}

function formatLogWhen(iso) {
  const date = new Date(iso);
  const day = new Intl.DateTimeFormat("it-IT", {
    day: "numeric",
    month: "short",
    timeZone: "Europe/Rome",
  })
    .format(date)
    .replaceAll(".", "");
  return `${day} ${formatTime(iso)}`;
}

function reminderTriggerLabel(trigger) {
  return {
    automatico: "automatico",
    manuale_singolo: "manuale",
    manuale_globale: "manuale globale",
    retry: "retry",
  }[trigger] || trigger;
}

function reminderChannelLabel(channel) {
  return {
    demo: "demo",
    twilio_template: "Twilio (template)",
    twilio_testo: "Twilio (testo)",
    cloud_api_template: "Cloud API (template)",
    cloud_api_testo: "Cloud API (testo)",
  }[channel] || channel;
}

function reminderDeliveryLabel(entry) {
  const status = String(entry.delivery_status || "").toLowerCase();
  if (status === "delivered") return "consegnato";
  if (status === "read") return "letto";
  if (status === "undelivered" || status === "failed") {
    const code = entry.error_code ? `${entry.error_code} ` : "";
    const hint = entry.error_detail || "";
    const detail = `${code}${hint}`.trim();
    return detail ? `non consegnato · ${detail}` : "non consegnato";
  }
  if (status === "sent") return "inviato";
  if (status === "queued" || status === "accepted" || status === "sending") return "invio";
  const detail = entry.outcome === "fallito" && entry.error_detail ? ` · ${entry.error_detail}` : "";
  return `${entry.outcome || ""}${detail}`;
}

function reminderBadgeHtml(item) {
  const logs = item.reminder_logs || [];
  const latest = [...logs].reverse().find((entry) => String(entry.channel || "").startsWith("twilio") || entry.delivery_status);
  const status = String(latest?.delivery_status || "").toLowerCase();
  if (status === "undelivered" || status === "failed" || latest?.outcome === "fallito" && latest?.delivery_status) {
    return `<span class="badge reminder failed">Promemoria non consegnato</span>`;
  }
  if (status === "read") return `<span class="badge reminder"><span class="ticks read">✓✓</span> Promemoria letto</span>`;
  if (status === "delivered") return `<span class="badge reminder"><span class="ticks delivered">✓✓</span> Promemoria consegnato</span>`;
  if (item.reminder_sent_at || status === "sent") return `<span class="badge reminder"><span class="ticks sent">✓</span> Promemoria inviato</span>`;
  return "";
}

function reminderLogHtml(logs) {
  if (!logs?.length) {
    return `<p class="reminder-log empty-log">Nessun invio promemoria registrato.</p>`;
  }
  const items = logs
    .map((entry) => {
      const label = reminderDeliveryLabel(entry);
      const failed = ["undelivered", "failed"].includes(String(entry.delivery_status || "").toLowerCase()) || entry.outcome === "fallito";
      return `<li class="${failed ? "delivery-failed" : ""}">${escapeHtml(formatLogWhen(entry.attempted_at))} · ${escapeHtml(reminderTriggerLabel(entry.trigger))} · ${escapeHtml(reminderChannelLabel(entry.channel))} · ${escapeHtml(label)}</li>`;
    })
    .join("");
  return `<ul class="reminder-log">${items}</ul>`;
}

function formatBannerWhen(iso) {
  const date = new Date(iso);
  const day = new Intl.DateTimeFormat("it-IT", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "Europe/Rome",
  })
    .format(date)
    .replaceAll(".", "")
    .replace(",", "");
  return `${day} alle ${formatTime(iso)}`;
}

function formatTime(iso) {
  return new Intl.DateTimeFormat("it-IT", TIME_FORMAT_24H).format(new Date(iso));
}

function romeClock(iso) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Rome",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(new Date(iso))
      .map((part) => [part.type, part.value]),
  );
  return `${parts.hour}:${parts.minute}`;
}

function appendLinkedText(parent, text) {
  const value = String(text ?? "");
  const regex = /(https?:\/\/[^\s]+)/g;
  let lastIndex = 0;
  let match;
  while ((match = regex.exec(value)) !== null) {
    if (match.index > lastIndex) {
      parent.append(document.createTextNode(value.slice(lastIndex, match.index)));
    }
    const raw = match[1];
    const url = raw.replace(/[),.;]+$/, "");
    const trailing = raw.slice(url.length);
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = url;
    parent.append(link);
    if (trailing) parent.append(document.createTextNode(trailing));
    lastIndex = match.index + raw.length;
  }
  if (lastIndex < value.length) {
    parent.append(document.createTextNode(value.slice(lastIndex)));
  }
}

function romeDay(iso) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Rome",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(iso));
}

function clientLabel(item) {
  // Prima prova con i dati dell'appuntamento/conversazione
  if (item.client_name) return item.client_name;
  if (item.profile_name) return item.profile_name;
  // Poi cerca nella rubrica fittizia per numero di telefono
  if (item.phone) {
    const contact = state.contacts.find((c) => c.phone === item.phone || c.phone === normalizeItalianMobile(item.phone));
    if (contact?.name) return contact.name;
  }
  return item.display_code || item.phone || "Cliente";
}

function normalizeDemoPhone(raw) {
  let digits = String(raw || "").trim();
  if (digits.toLowerCase().startsWith("whatsapp:")) {
    digits = digits.split(":").slice(1).join(":").trim();
  }
  digits = digits.replace(/\D/g, "");
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.length === 10 && digits.startsWith("3")) digits = `39${digits}`;
  return digits;
}

function contactLabel(contact) {
  if (!contact?.phone) return "";
  return contact.name ? `${contact.name} · ${contact.phone}` : contact.phone;
}

function upsertContact(contact) {
  if (!contact?.phone) return;
  const existing = state.contacts.findIndex((item) => item.phone === contact.phone);
  if (existing >= 0) state.contacts[existing] = contact;
  else state.contacts.push(contact);
}

function renderContactSelect() {
  const select = document.querySelector("#preset-phone");
  const row = document.querySelector("#preset-row");
  const clientSelect = document.querySelector("#client-select");
  const contacts = state.contacts.filter((item) => item.phone);
  
  if (clientSelect) {
    clientSelect.innerHTML = contacts.length
      ? contacts.map((item) => `<option value="${escapeHtml(item.phone)}" ${item.phone === state.phone ? "selected" : ""}>${escapeHtml(contactLabel(item))}</option>`).join("")
      : `<option value="">Nessun cliente</option>`;
    if (state.phone) clientSelect.value = state.phone;
  }
  
  if (!select || !row) return;
  if (!contacts.length) {
    row.hidden = true;
    select.innerHTML = "";
    return;
  }
  row.hidden = false;
  select.innerHTML = contacts
    .map((item) => `<option value="${escapeHtml(item.phone)}" ${item.phone === state.phone ? "selected" : ""}>${escapeHtml(contactLabel(item))}</option>`)
    .join("");
  if (state.phone) select.value = state.phone;
}

async function openChatForPhone(rawPhone) {
  const phone = normalizeDemoPhone(rawPhone);
  if (!phone) {
    state.error = "Inserisci un numero di telefono.";
    showError();
    return;
  }
  // Cerca prima nella rubrica locale
  const localContact = state.contacts.find((c) => c.phone === phone);
  if (localContact?.name) {
    state.phone = phone;
    state.profileName = localContact.name;
    const input = document.querySelector("#phone-input");
    if (input) input.value = phone;
    renderContactSelect();
    await loadAll();
    return;
  }
  // Altrimenti usa l'API demo
  const contact = await api.demoContact(phone);
  state.phone = contact.phone;
  state.profileName = contact.name || "";
  upsertContact(contact);
  const input = document.querySelector("#phone-input");
  if (input) input.value = contact.phone;
  renderContactSelect();
  await loadAll();
}

function normalizeItalianMobile(raw) {
  let digits = String(raw || "").trim();
  if (digits.toLowerCase().startsWith("whatsapp:")) {
    digits = digits.split(":").slice(1).join(":").trim();
  }
  digits = digits.replace(/\D/g, "");
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.length === 10 && digits.startsWith("3")) digits = `39${digits}`;
  if (digits.length === 12 && digits.startsWith("393")) return digits;
  return "";
}

function activeServices() {
  return state.services.filter((item) => item.active);
}

function defaultAppointmentServiceId() {
  const active = activeServices();
  if (state.slotServiceId && active.some((item) => item.id === state.slotServiceId)) {
    return state.slotServiceId;
  }
  return active[0]?.id || null;
}

function emptyAppointmentForm() {
  return {
    open: true,
    mode: "create",
    appointmentId: null,
    serviceId: defaultAppointmentServiceId(),
    day: state.selectedDay,
    startTime: "",
    startAt: "",
    clientName: "",
    phone: "",
    notes: "",
    originalName: "",
    originalPhone: "",
    availability: null,
    error: "",
    loadingAvailability: false,
    submitting: false,
    shouldFocus: true,
  };
}

function appointmentFormPrivacyHint() {
  if (!state.settings?.privacy_minimal_db) return "";
  if (state.settings?.google_calendar_enabled) {
    return "Privacy attiva: nome e telefono non restano sul database. In modifica, se Google Calendar è attivo, i nuovi dati aggiornano l'evento; le note non si possono conservare. Lascia il telefono vuoto per non cambiarlo.";
  }
  return "Privacy attiva: nome, telefono e note non restano sul server. Puoi comunque cambiare servizio, giorno e orario. Per aggiornare nome o telefono attiva Google Calendar, oppure disattiva PRIVACY_MINIMAL_DB. Lascia il telefono vuoto per non cambiarlo.";
}

function romeLocalIso(day, time) {
  if (!day || !time) return "";
  const [year, month, dayNum] = day.split("-").map(Number);
  const [hour, minute] = time.split(":").map(Number);
  if (![year, month, dayNum, hour, minute].every((value) => Number.isFinite(value))) return "";
  let utc = Date.UTC(year, month - 1, dayNum, hour, minute, 0);
  for (let i = 0; i < 4; i += 1) {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("en-CA", {
        timeZone: "Europe/Rome",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hourCycle: "h23",
      })
        .formatToParts(new Date(utc))
        .map((part) => [part.type, part.value]),
    );
    const asUtc = Date.UTC(
      Number(parts.year),
      Number(parts.month) - 1,
      Number(parts.day),
      Number(parts.hour),
      Number(parts.minute),
      Number(parts.second),
    );
    utc += Date.UTC(year, month - 1, dayNum, hour, minute, 0) - asUtc;
  }
  return new Date(utc).toISOString();
}

function intervalLabel(item) {
  return `${formatTime(item.start_at)}–${formatTime(item.end_at)}`;
}

function reminderHoursLabel() {
  const hours = Number(state.settings?.reminder_hours_before);
  if (!Number.isFinite(hours) || hours <= 0) return "";
  return hours === 1 ? "1 ora" : `${hours} ore`;
}

function automaticReminderHint() {
  if (state.settings?.reminders_enabled === false) {
    return "I promemoria automatici sono disattivati.";
  }
  const hours = reminderHoursLabel();
  if (hours) {
    return `Il promemoria parte in automatico circa ${hours} prima dell'appuntamento.`;
  }
  return "Il promemoria parte in automatico qualche ora prima dell'appuntamento.";
}

function manualReminderHint() {
  return "Il pulsante Invia promemoria manda subito solo i promemoria già in scadenza.";
}

function appointmentReminderNotice(saved = {}, verb = "salvato") {
  const when = saved.start_at ? formatBannerWhen(saved.start_at) : "";
  const head = when ? `Appuntamento ${verb} per ${when}.` : `Appuntamento ${verb}.`;
  if (saved.reminder_status === "disabled" || state.settings?.reminders_enabled === false) {
    return `${head} I promemoria automatici sono disattivati.`;
  }
  if (saved.reminder_status === "sent") {
    const sentAt = saved.reminder_sent_at ? formatTime(saved.reminder_sent_at) : "";
    return sentAt
      ? `${head} Promemoria WhatsApp inviato adesso, alle ${sentAt}.`
      : `${head} Promemoria WhatsApp inviato adesso.`;
  }
  if (saved.reminder_status === "failed") {
    if (saved.reminder_retry_at) {
      return `${head} Invio del promemoria non riuscito, riprovo alle ${formatTime(saved.reminder_retry_at)}.`;
    }
    return `${head} Invio del promemoria non riuscito. Nessun nuovo tentativo automatico è previsto.`;
  }
  const scheduledAt = saved.reminder_scheduled_at || saved.reminder_trigger_at;
  if (saved.reminder_status === "scheduled" && scheduledAt) {
    return `${head} Il promemoria WhatsApp partirà in automatico ${formatBannerWhen(scheduledAt)}.`;
  }
  return `${head} I promemoria automatici sono disattivati.`;
}

function appointmentSavedNotice(created = {}) {
  return appointmentReminderNotice(created, "salvato");
}

function appointmentFormReminderHint() {
  return `Non invia un WhatsApp di conferma. ${automaticReminderHint()} ${manualReminderHint()}`;
}

function appointmentUpdatedNotice(updated = {}) {
  return appointmentReminderNotice(updated, "aggiornato");
}

function sendRemindersTitle() {
  const hours = reminderHoursLabel();
  if (state.settings?.reminders_enabled === false) {
    return "Invia subito i promemoria già in scadenza. I promemoria automatici sono disattivati. Nella demo include anche gli appuntamenti di domani.";
  }
  if (hours) {
    return `Invia subito i promemoria già in scadenza. In automatico partono circa ${hours} prima. Nella demo include anche gli appuntamenti di domani.`;
  }
  return "Invia subito i promemoria già in scadenza. Nella demo include anche gli appuntamenti di domani.";
}

function privacyHint() {
  if (state.settings?.privacy_minimal_db && state.settings?.google_calendar_enabled) {
    return "Privacy attiva: i nomi in chiaro restano solo su Google Calendar e vengono letti al volo per agenda e conversazioni. Se il calendario non risponde, compare il codice Cliente #XXXX.";
  }
  if (state.settings?.privacy_minimal_db) {
    return "Privacy attiva: in agenda e conversazioni compare il codice Cliente #XXXX, generato dal numero. Con Google Calendar attivo i nomi reali si possono leggere al volo dal calendario, senza salvarli sul database.";
  }
  return "Privacy disattivata: agenda e conversazioni mostrano i nomi salvati sul server.";
}

function shiftMonth(month, delta) {
  const [year, mon] = month.split("-").map(Number);
  const date = new Date(Date.UTC(year, mon - 1 + delta, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`;
}

function monthLabel(month) {
  const [year, mon] = month.split("-").map(Number);
  return `${MONTHS[mon - 1]} ${year}`;
}

function calendarCells(month) {
  const [year, mon] = month.split("-").map(Number);
  const first = new Date(Date.UTC(year, mon - 1, 1));
  const mondayIndex = (first.getUTCDay() + 6) % 7;
  const daysInMonth = new Date(Date.UTC(year, mon, 0)).getUTCDate();
  const cells = [];
  for (let i = 0; i < mondayIndex; i += 1) cells.push(null);
  for (let day = 1; day <= daysInMonth; day += 1) {
    cells.push(`${month}-${String(day).padStart(2, "0")}`);
  }
  while (cells.length % 7 !== 0) cells.push(null);
  return cells;
}

async function refreshChat() {
  if (!state.phone) {
    state.messages = [];
    state.handover = false;
    state.conversations = await api.conversations();
    return;
  }
  const session = await api.session(state.phone);
  state.lookupId = session.lookup_id;
  state.displayCode = session.display_code;
  state.messages = await api.messages(state.phone);
  const conversations = await api.conversations();
  state.conversations = conversations;
  state.handover = Boolean(session.handover_active);
}

async function refreshDashboard() {
  const [services, hours, conversations] = await Promise.all([
    api.services(),
    api.hours(),
    api.conversations(),
  ]);
  state.services = services;
  state.hours = hours;
  state.conversations = conversations;
  if (!state.slotServiceId && services.find((item) => item.active)) {
    state.slotServiceId = services.find((item) => item.active).id;
  }
  if (state.tab === "agenda") {
    state.monthAppointments = await api.appointments({
      status: "confirmed",
      month: state.calendarMonth,
    });
    state.appointments = state.monthAppointments.filter((item) => romeDay(item.start_at) === state.selectedDay);
  } else {
    state.appointments = await api.appointments({ status: "confirmed" });
  }
  if (state.tab === "slots" && state.slotServiceId) {
    state.slots = await api.slots(state.slotServiceId, state.day);
  }
}

function renderChat() {
  const chat = document.querySelector("#chat");
  if (!chat) return;
  if (!state.messages.length) {
    chat.innerHTML = `<p class="empty">Nessun messaggio. Scrivi per iniziare la conversazione.</p>`;
    return;
  }
  chat.innerHTML = `
    <div class="chat-split">
      <div class="chat-column chat-column-in">
        <div class="chat-column-header">Cliente</div>
        <div class="chat-messages" id="chat-in"></div>
      </div>
      <div class="chat-column chat-column-out">
        <div class="chat-column-header">Operatrice / Bot</div>
        <div class="chat-messages" id="chat-out"></div>
      </div>
    </div>
  `;
  const chatIn = chat.querySelector("#chat-in");
  const chatOut = chat.querySelector("#chat-out");
  for (const message of state.messages) {
    const outbound = message.direction === "outbound";
    const isOperator = message.sender === "operator";
    const senderLabel = isOperator ? "Operatrice" : "Bot";
    const bubble = el(`<div class="bubble ${outbound ? "out" : "in"} ${isOperator ? "operator" : ""}"></div>`);
    bubble.append(el(`<div class="sender-label">${senderLabel}</div>`));
    appendLinkedText(bubble, message.body || "");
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
    if (outbound) {
      chatOut.append(bubble);
    } else {
      chatIn.append(bubble);
    }
  }
  chatIn.scrollTop = chatIn.scrollHeight;
  chatOut.scrollTop = chatOut.scrollHeight;
}

function renderAgenda(body) {
  const byDay = new Map();
  for (const item of state.monthAppointments.filter((row) => row.status === "confirmed")) {
    const key = romeDay(item.start_at);
    if (!byDay.has(key)) byDay.set(key, []);
    byDay.get(key).push(item);
  }
  body.innerHTML = `
    <p class="hint">${escapeHtml(privacyHint())}</p>
    <div class="dash-toolbar calendar-toolbar">
      <button class="ghost" id="month-prev" type="button">Mese precedente</button>
      <strong id="month-label">${escapeHtml(monthLabel(state.calendarMonth))}</strong>
      <button class="ghost" id="month-next" type="button">Mese successivo</button>
      <button class="ghost" id="month-today" type="button">Oggi</button>
      <button class="ghost" id="reload-agenda" type="button">Aggiorna</button>
      <button class="primary" id="new-appointment" type="button">Nuovo appuntamento</button>
      <button class="primary" id="send-reminders" type="button" title="${escapeHtml(sendRemindersTitle())}">Invia promemoria</button>
    </div>
    ${state.agendaNotice ? `<p class="notice" id="agenda-notice">${escapeHtml(state.agendaNotice)}</p>` : ""}
    ${state.reminderNotice ? `<p class="notice" id="reminder-notice">${escapeHtml(state.reminderNotice)}</p>` : ""}
    <div class="agenda-layout">
      <div class="calendar">
        <div class="calendar-weekdays">${WEEKDAYS_SHORT.map((label) => `<span>${label}</span>`).join("")}</div>
        <div class="calendar-grid" id="calendar-grid"></div>
      </div>
      <section class="day-detail">
        <h2 id="day-detail-title"></h2>
        <div class="cards" id="agenda-list"></div>
      </section>
    </div>
  `;
  body.querySelector("#month-prev").addEventListener("click", async () => {
    state.calendarMonth = shiftMonth(state.calendarMonth, -1);
    if (!state.selectedDay.startsWith(state.calendarMonth)) {
      state.selectedDay = `${state.calendarMonth}-01`;
    }
    await loadAll();
  });
  body.querySelector("#month-next").addEventListener("click", async () => {
    state.calendarMonth = shiftMonth(state.calendarMonth, 1);
    if (!state.selectedDay.startsWith(state.calendarMonth)) {
      state.selectedDay = `${state.calendarMonth}-01`;
    }
    await loadAll();
  });
  body.querySelector("#month-today").addEventListener("click", async () => {
    const current = romeToday();
    state.calendarMonth = monthKey(current);
    state.selectedDay = current;
    state.day = current;
    await loadAll();
  });
  body.querySelector("#reload-agenda").addEventListener("click", loadAll);
  body.querySelector("#new-appointment").addEventListener("click", openAppointmentForm);
  body.querySelector("#send-reminders").addEventListener("click", sendDueReminders);

  const grid = body.querySelector("#calendar-grid");
  for (const day of calendarCells(state.calendarMonth)) {
    if (!day) {
      grid.append(el(`<div class="calendar-cell empty-cell"></div>`));
      continue;
    }
    const items = byDay.get(day) || [];
    const cell = el(`
      <button type="button" class="calendar-cell ${day === state.selectedDay ? "selected" : ""} ${day === romeToday() ? "today" : ""}">
        <span class="calendar-daynum">${Number(day.slice(8))}</span>
        <span class="calendar-events"></span>
      </button>
    `);
    const events = cell.querySelector(".calendar-events");
    if (items.length) {
      events.append(el(`<span class="calendar-count">${items.length}</span>`));
    }
    for (const item of items.slice(0, 3)) {
      events.append(
        el(`<span class="calendar-event">${escapeHtml(formatTime(item.start_at))} · ${escapeHtml(item.service_name)} · ${escapeHtml(clientLabel(item))}</span>`),
      );
    }
    if (items.length > 3) {
      events.append(el(`<span class="calendar-more">+${items.length - 3} altri</span>`));
    }
    cell.addEventListener("click", async () => {
      state.selectedDay = day;
      state.day = day;
      await loadAll();
    });
    grid.append(cell);
  }

  const selectedLabel = new Intl.DateTimeFormat("it-IT", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Europe/Rome",
  }).format(new Date(`${state.selectedDay}T12:00:00`));
  body.querySelector("#day-detail-title").textContent = `Appuntamenti di ${selectedLabel}`;
  const list = body.querySelector("#agenda-list");
  const rows = (byDay.get(state.selectedDay) || []).slice().sort((a, b) => a.start_at.localeCompare(b.start_at));
  if (!rows.length) {
    list.innerHTML = `<p class="empty">Nessun appuntamento in questa data.</p>`;
  }
  for (const item of rows) {
    const reminderBadge = reminderBadgeHtml(item);
    const card = el(`
      <article class="item agenda-item">
        <div>
          <h3>${escapeHtml(clientLabel(item))} · ${escapeHtml(item.service_name)}</h3>
          <p>${formatWhen(item.start_at)} · ${escapeHtml(state.settings?.privacy_minimal_db ? (item.display_code || item.phone) : (item.phone || item.display_code))}</p>
          ${reminderBadge}
          ${reminderLogHtml(item.reminder_logs)}
        </div>
        <div class="item-actions">
          <button class="ghost" type="button" data-action="remind" title="Invia subito il promemoria di questo appuntamento, anche se è già partito o se manca ancora tempo. Se il promemoria automatico non è ancora partito, resterà programmato.">Invia promemoria</button>
          <button class="ghost" type="button" data-action="edit">Modifica</button>
          <button class="danger" type="button" data-action="delete">Elimina</button>
        </div>
      </article>
    `);
    card.querySelector("[data-action=remind]").addEventListener("click", () => sendAgendaAppointmentReminder(item));
    card.querySelector("[data-action=edit]").addEventListener("click", () => openAppointmentEdit(item));
    card.querySelector("[data-action=delete]").addEventListener("click", () => deleteAgendaAppointment(item));
    list.append(card);
  }
}

async function loadAppointmentAvailability({ keepError = false } = {}) {
  const form = state.appointmentForm;
  if (!form?.open || !form.serviceId || !form.day) return;
  form.loadingAvailability = true;
  if (!keepError) form.error = "";
  form.startAt = form.startTime ? romeLocalIso(form.day, form.startTime) : "";
  paintAppointmentAvailability();
  try {
    form.availability = await api.availability(
      form.serviceId,
      form.day,
      form.startAt || undefined,
      form.appointmentId || undefined,
    );
  } catch (error) {
    form.availability = null;
    form.error = error.message;
  } finally {
    form.loadingAvailability = false;
    paintAppointmentAvailability();
  }
}

async function openAppointmentForm() {
  state.agendaNotice = "";
  state.appointmentForm = emptyAppointmentForm();
  renderAppointmentForm();
  await loadAppointmentAvailability();
}

async function openAppointmentEdit(item) {
  state.agendaNotice = "";
  const privacy = Boolean(state.settings?.privacy_minimal_db);
  state.appointmentForm = {
    ...emptyAppointmentForm(),
    mode: "edit",
    appointmentId: item.id,
    serviceId: item.service_id || defaultAppointmentServiceId(),
    day: romeDay(item.start_at),
    startTime: romeClock(item.start_at),
    startAt: item.start_at,
    clientName: item.client_name || "",
    phone: privacy ? "" : item.phone || "",
    notes: item.notes || "",
    originalName: item.client_name || "",
    originalPhone: privacy ? "" : item.phone || "",
  };
  renderAppointmentForm();
  await loadAppointmentAvailability();
}

async function sendAgendaAppointmentReminder(item) {
  state.error = "";
  try {
    const result = await api.sendAppointmentReminder(item.id);
    const when = result.log?.attempted_at ? formatTime(result.log.attempted_at) : "";
    if (result.log?.outcome === "inviato") {
      state.agendaNotice = when
        ? `Promemoria WhatsApp inviato adesso, alle ${when}.`
        : "Promemoria WhatsApp inviato adesso.";
    } else {
      state.agendaNotice = result.message || "Invio del promemoria non riuscito.";
    }
    await loadAll();
  } catch (error) {
    state.agendaNotice = "";
    state.error = error.message;
    showError();
  }
}

async function deleteAgendaAppointment(item) {
  const when = formatWhen(item.start_at);
  const confirmed = window.confirm(
    `Eliminare definitivamente l'appuntamento di ${clientLabel(item)} (${item.service_name}, ${when})?\n\nL'operazione è irreversibile: l'appuntamento verrà rimosso dall'agenda, il timer del promemoria verrà cancellato e, se Google Calendar è attivo, verrà eliminato anche l'evento collegato. Non verrà inviato alcun messaggio WhatsApp alla cliente.`,
  );
  if (!confirmed) return;
  try {
    await api.deleteAppointment(item.id);
    state.agendaNotice = "Appuntamento eliminato in modo definitivo. Nessun messaggio WhatsApp è stato inviato.";
    await loadAll();
  } catch (error) {
    state.error = error.message;
    showError();
  }
}

function closeAppointmentForm() {
  state.appointmentForm = null;
  renderAppointmentForm();
}

function paintAppointmentAvailability() {
  const form = state.appointmentForm;
  const panel = document.querySelector("#appointment-availability");
  const errorNode = document.querySelector("#appointment-form-error");
  if (errorNode) errorNode.textContent = form?.error || "";
  if (!form?.open || !panel) return;

  if (form.loadingAvailability) {
    panel.innerHTML = `<p class="empty">Controllo disponibilità…</p>`;
    return;
  }

  const availability = form.availability;
  if (!availability) {
    panel.innerHTML = `<p class="empty">Scegli servizio e giorno per vedere gli intervalli occupati e liberi.</p>`;
    return;
  }

  const check = availability.check;
  let statusHtml = `<p class="availability-status idle">Scegli un orario qualsiasi, anche fuori dalla griglia degli slot. Il controllo considera la durata del servizio.</p>`;
  if (form.startTime && check) {
    const kind = !check.available ? "busy" : check.outside_hours ? "warn" : "free";
    const warnings = (check.warnings || []).map((item) => `<p class="availability-warning">${escapeHtml(item)}</p>`).join("");
    statusHtml = `
      <p class="availability-status ${kind}">${escapeHtml(check.message)}</p>
      ${warnings}
    `;
  }

  const occupied = availability.occupied || [];
  const free = availability.free || [];
  const occupiedHtml = occupied.length
    ? occupied.map((item) => `<li>${escapeHtml(item.label)}</li>`).join("")
    : `<li class="muted">Nessun intervallo occupato in questo giorno.</li>`;
  const freeHtml = free.length
    ? free
        .map((item) => {
          const note = item.fits_duration ? "" : " · troppo breve per questo servizio";
          return `<li>${escapeHtml(item.label || intervalLabel(item))}${escapeHtml(note)}</li>`;
        })
        .join("")
    : `<li class="muted">Nessun intervallo libero negli orari di apertura.</li>`;

  panel.innerHTML = `
    ${statusHtml}
    <div class="day-occupancy">
      <section>
        <h3>Occupati</h3>
        <ul>${occupiedHtml}</ul>
      </section>
      <section>
        <h3>Liberi</h3>
        <ul>${freeHtml}</ul>
      </section>
    </div>
  `;
}

function renderAppointmentForm() {
  document.querySelector("#appointment-modal")?.remove();
  const form = state.appointmentForm;
  if (!form?.open || state.tab !== "agenda") return;

  const services = activeServices();
  const editing = form.mode === "edit";
  const privacyNote = state.settings?.privacy_minimal_db
    ? "Con la privacy attiva il nome e il telefono non restano in chiaro sul server: in agenda compare il codice Cliente #XXXX, oppure il nome letto da Google Calendar se è attivo."
    : "Nome e telefono restano visibili in agenda.";
  const editPrivacyHint = editing ? appointmentFormPrivacyHint() : "";
  const phoneRequired = !(editing && state.settings?.privacy_minimal_db);
  const modal = el(`
    <div class="modal-backdrop" id="appointment-modal" role="presentation">
      <div class="modal-card appointment-modal" role="dialog" aria-modal="true" aria-labelledby="appointment-form-title">
        <div class="modal-header">
          <h2 id="appointment-form-title">${editing ? "Modifica appuntamento" : "Nuovo appuntamento"}</h2>
          <button class="ghost" id="appointment-form-close" type="button">Chiudi</button>
        </div>
        <p class="hint">${editing ? "Aggiorna servizio, giorno, orario o dati della cliente. Il controllo di disponibilità esclude questo appuntamento." : "Per prenotazioni prese al telefono o in studio. Puoi scegliere qualsiasi orario: il controllo usa la durata del servizio."} ${escapeHtml(appointmentFormReminderHint())} ${escapeHtml(privacyNote)} ${escapeHtml(editPrivacyHint)}</p>
        <form class="appointment-form" id="appointment-form">
          <label>
            Servizio
            <select name="service_id" required></select>
          </label>
          <label>
            Giorno
            <input name="day" type="date" required value="${escapeHtml(form.day)}" />
          </label>
          <label>
            Orario di inizio (24 ore)
            ${time24FieldHtml({ name: "start_time", value: form.startTime, required: true, hourLabel: "Ora di inizio (00–23)", minuteLabel: "Minuti di inizio (00–59)" })}
          </label>
          <div class="full availability-panel" id="appointment-availability"></div>
          <label>
            Nome cliente
            <input name="client_name" required minlength="2" maxlength="120" value="${escapeHtml(form.clientName)}" placeholder="Nome e cognome" />
          </label>
          <label>
            Telefono
            <input name="phone" ${phoneRequired ? "required" : ""} value="${escapeHtml(form.phone)}" placeholder="${phoneRequired ? "+39 333 1234567" : "Lascia vuoto per non modificare"}" inputmode="tel" autocomplete="tel" />
          </label>
          <label class="full">
            Note (facoltative)
            <textarea name="notes" maxlength="500" rows="2" placeholder="Preferenze o dettagli utili">${escapeHtml(form.notes)}</textarea>
          </label>
          <p class="error full" id="appointment-form-error">${escapeHtml(form.error)}</p>
          <div class="modal-actions">
            <button class="ghost" id="appointment-form-cancel" type="button">Annulla</button>
            <button class="primary" type="submit" ${form.submitting ? "disabled" : ""}>${form.submitting ? "Salvataggio…" : editing ? "Salva modifiche" : "Salva appuntamento"}</button>
          </div>
        </form>
      </div>
    </div>
  `);

  const serviceSelect = modal.querySelector("select[name=service_id]");
  if (!services.length) {
    serviceSelect.append(el(`<option value="">Nessun servizio attivo</option>`));
    serviceSelect.disabled = true;
  } else {
    for (const service of services) {
      serviceSelect.append(
        el(`<option value="${service.id}" ${service.id === form.serviceId ? "selected" : ""}>${escapeHtml(service.name)} (${service.duration_minutes} min)</option>`),
      );
    }
  }

  const timeField = modal.querySelector("[data-time24]");
  paintAppointmentAvailability();

  const syncFields = () => {
    form.serviceId = Number(serviceSelect.value) || null;
    form.day = modal.querySelector("input[name=day]").value;
    form.startTime = readTime24(timeField);
    form.startAt = form.startTime ? romeLocalIso(form.day, form.startTime) : "";
    form.clientName = modal.querySelector("input[name=client_name]").value;
    form.phone = modal.querySelector("input[name=phone]").value;
    form.notes = modal.querySelector("textarea[name=notes]").value;
  };

  bindTime24(timeField, async () => {
    syncFields();
    await loadAppointmentAvailability();
  });

  modal.querySelector("#appointment-form-close").addEventListener("click", closeAppointmentForm);
  modal.querySelector("#appointment-form-cancel").addEventListener("click", closeAppointmentForm);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeAppointmentForm();
  });
  modal.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAppointmentForm();
  });
  serviceSelect.addEventListener("change", async () => {
    syncFields();
    await loadAppointmentAvailability();
  });
  modal.querySelector("input[name=day]").addEventListener("change", async () => {
    syncFields();
    await loadAppointmentAvailability();
  });
  modal.querySelector("#appointment-form").addEventListener("input", syncFields);
  modal.querySelector("#appointment-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    syncFields();
    await submitAppointmentForm();
  });

  document.body.append(modal);
  if (form.error) {
    const card = modal.querySelector(".modal-card");
    if (card) card.scrollTop = card.scrollHeight;
  } else if (form.shouldFocus) {
    form.shouldFocus = false;
    modal.querySelector("select[name=service_id]")?.focus();
  }
}

async function submitAppointmentForm() {
  const form = state.appointmentForm;
  if (!form) return;
  form.error = "";
  if (!form.serviceId) {
    form.error = "Scegli un servizio attivo.";
    renderAppointmentForm();
    return;
  }
  if (!form.startTime || !isTime24(form.startTime) || !form.startAt) {
    form.error = "Scegli un orario di inizio nel formato 24 ore (HH:MM).";
    renderAppointmentForm();
    return;
  }
  if (form.availability?.check && !form.availability.check.available) {
    form.error = form.availability.check.message;
    renderAppointmentForm();
    return;
  }
  if (String(form.clientName || "").trim().length < 2) {
    form.error = "Inserisci un nome valido.";
    renderAppointmentForm();
    return;
  }
  const phoneValue = String(form.phone || "").trim();
  const phoneOptional = form.mode === "edit" && state.settings?.privacy_minimal_db && !phoneValue;
  if (!phoneOptional && !normalizeItalianMobile(phoneValue)) {
    form.error = "Numero di telefono non valido. Inserisci un cellulare italiano, con o senza +39.";
    renderAppointmentForm();
    return;
  }
  form.submitting = true;
  renderAppointmentForm();
  try {
    const payload = {
      phone: phoneValue,
      client_name: form.clientName.trim(),
      service_id: form.serviceId,
      start_at: form.startAt,
      notes: form.notes.trim(),
    };
    const saved = form.mode === "edit"
      ? await api.updateAppointment(form.appointmentId, payload)
      : await api.createAppointment(payload);
    const savedDay = romeDay(saved.start_at);
    state.selectedDay = savedDay;
    state.day = savedDay;
    state.calendarMonth = monthKey(savedDay);
    state.appointmentForm = null;
    state.agendaNotice = form.mode === "edit"
      ? appointmentUpdatedNotice(saved)
      : appointmentSavedNotice(saved);
    await loadAll();
  } catch (error) {
    form.submitting = false;
    form.error = error.message;
    if (/occupato|sovrappone|già passato/i.test(error.message)) {
      await loadAppointmentAvailability({ keepError: true });
      form.error = error.message;
    }
    renderAppointmentForm();
  }
}

function renderContacts(body) {
  body.innerHTML = `
    <p class="hint">Rubrica fittizia per la demo. I contatti sono solo di esempio, non sono dati reali delle clienti.</p>
    <form class="service-form" id="contact-form">
      <input name="first_name" placeholder="Nome" required minlength="2" maxlength="80" />
      <input name="last_name" placeholder="Cognome" required minlength="2" maxlength="80" />
      <input name="phone" placeholder="+39 333 1234567" required inputmode="tel" autocomplete="tel" />
      <button class="primary" type="submit">Aggiungi contatto</button>
    </form>
    <p class="error" id="contact-error"></p>
    <div class="cards" id="contact-list"></div>
  `;

  const list = body.querySelector("#contact-list");
  const contacts = state.contacts.filter((item) => item.phone);
  if (!contacts.length) {
    list.innerHTML = `<p class="empty">Nessun contatto in rubrica. Aggiungine uno con il modulo sopra.</p>`;
  }
  for (const contact of contacts) {
    const fullName = contact.name || "Senza nome";
    const card = el(`
      <article class="item">
        <div>
          <h3>${escapeHtml(fullName)}</h3>
          <p>${escapeHtml(contact.phone)}</p>
        </div>
        <div class="item-actions">
          <button class="ghost" type="button" data-action="chat">Apri chat</button>
          <button class="danger" type="button" data-action="delete">Elimina</button>
        </div>
      </article>
    `);
    card.querySelector("[data-action=chat]").addEventListener("click", async () => {
      await openChatForPhone(contact.phone);
      state.tab = "chat";
      syncTabs();
      await loadAll();
    });
    card.querySelector("[data-action=delete]").addEventListener("click", () => {
      const confirmed = window.confirm(`Eliminare «${fullName}» dalla rubrica fittizia?`);
      if (!confirmed) return;
      state.contacts = state.contacts.filter((item) => item.phone !== contact.phone);
      if (state.phone === contact.phone) {
        state.phone = "";
        state.profileName = "";
      }
      renderContactSelect();
      renderDashboard();
    });
    list.append(card);
  }

  body.querySelector("#contact-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const firstName = String(data.get("first_name") || "").trim();
    const lastName = String(data.get("last_name") || "").trim();
    const phoneRaw = String(data.get("phone") || "").trim();
    const errorEl = body.querySelector("#contact-error");
    errorEl.textContent = "";

    if (firstName.length < 2 || lastName.length < 2) {
      errorEl.textContent = "Inserisci nome e cognome validi.";
      return;
    }
    const phone = normalizeItalianMobile(phoneRaw);
    if (!phone) {
      errorEl.textContent = "Numero non valido. Inserisci un cellulare italiano, con o senza +39.";
      return;
    }
    if (state.contacts.some((item) => item.phone === phone)) {
      errorEl.textContent = "Esiste già un contatto con questo numero.";
      return;
    }

    const contact = { phone, name: `${firstName} ${lastName}`.trim() };
    upsertContact(contact);
    form.reset();
    renderContactSelect();
    renderDashboard();
  });
}

function renderDashboard() {
  const body = document.querySelector("#dash-body");
  if (!body) return;
  if (state.tab === "security") {
    renderSecurity(body);
    return;
  }
  if (state.tab === "settings") {
    renderSettings(body);
    return;
  }
  if (state.tab === "contacts") {
    renderContacts(body);
    return;
  }
  if (state.tab === "agenda") {
    renderAgenda(body);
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
    body.innerHTML = `
      <p class="hint">Un servizio disattivato resta in elenco e si può riattivare. Un servizio eliminato sparisce per sempre e non si può recuperare.</p>
      <form class="service-form" id="service-form">
        <input name="name" placeholder="Nome servizio" required minlength="2" />
        <input name="short_name" placeholder="Nome breve" required maxlength="24" />
        <input name="duration_minutes" type="number" min="1" max="240" placeholder="Minuti" required />
        <input name="description" placeholder="Descrizione" maxlength="240" />
        <button class="primary" type="submit">Aggiungi servizio</button>
      </form>
      <div class="cards" id="service-list"></div>
    `;
    body.querySelector("#service-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = new FormData(form);
      try {
        await api.createService({
          name: String(data.get("name") || "").trim(),
          short_name: String(data.get("short_name") || "").trim(),
          duration_minutes: Number(data.get("duration_minutes")),
          description: String(data.get("description") || "").trim(),
          active: true,
        });
        form.reset();
        await loadAll();
      } catch (error) {
        state.error = error.message;
        showError();
      }
    });
    const list = body.querySelector("#service-list");
    if (!state.services.length) {
      list.innerHTML = `<p class="empty">Nessun servizio. Aggiungine uno con il modulo sopra.</p>`;
    }
    for (const service of state.services) {
      const card = el(`
        <article class="item ${service.active ? "" : "inactive"}">
          <div>
            <h3>${escapeHtml(service.name)} ${service.active ? "" : `<span class="badge off">Disattivato</span>`}</h3>
            <p>${service.duration_minutes} minuti · ${escapeHtml(service.description || "")}</p>
          </div>
          <div class="item-actions">
            <button class="ghost" type="button" data-action="toggle">${service.active ? "Disattiva" : "Riattiva"}</button>
            <button class="danger" type="button" data-action="delete">Elimina</button>
          </div>
        </article>
      `);
      card.querySelector("[data-action=toggle]").addEventListener("click", async () => {
        try {
          await api.updateService(service.id, {
            name: service.name,
            short_name: service.short_name,
            duration_minutes: service.duration_minutes,
            description: service.description || "",
            active: !service.active,
          });
          await loadAll();
        } catch (error) {
          state.error = error.message;
          showError();
        }
      });
      card.querySelector("[data-action=delete]").addEventListener("click", async () => {
        const confirmed = window.confirm(
          `Eliminare definitivamente «${service.name}»?\n\nL'operazione è irreversibile: il servizio non potrà essere recuperato. Se ci sono appuntamenti confermati futuri, l'eliminazione verrà bloccata.`,
        );
        if (!confirmed) return;
        try {
          await api.deleteService(service.id);
          await loadAll();
        } catch (error) {
          state.error = error.message;
          showError();
        }
      });
      list.append(card);
    }
    return;
  }

  if (state.tab === "hours") {
    body.innerHTML = `
      <p class="empty">Gli orari guidano il calcolo degli slot. Inseriscili in formato 24 ore (HH:MM). Salva per applicarli al bot.</p>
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
            <select class="hour-weekday">${WEEKDAYS.map((label, weekday) => `<option value="${weekday}" ${weekday === item.weekday ? "selected" : ""}>${label}</option>`).join("")}</select>
            ${time24FieldHtml({ value: normalizeTime24(item.start_time), required: true, hourLabel: "Ora di inizio fascia (00–23)", minuteLabel: "Minuti di inizio fascia (00–59)" })}
            ${time24FieldHtml({ value: normalizeTime24(item.end_time), required: true, hourLabel: "Ora di fine fascia (00–23)", minuteLabel: "Minuti di fine fascia (00–59)" })}
            <button class="danger" type="button">Rimuovi</button>
          </div>
        `);
        const weekday = row.querySelector(".hour-weekday");
        const [startField, endField] = row.querySelectorAll("[data-time24]");
        weekday.addEventListener("change", () => { draft[index].weekday = Number(weekday.value); });
        bindTime24(startField, (value) => { if (value) draft[index].start_time = value; });
        bindTime24(endField, (value) => { if (value) draft[index].end_time = value; });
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
      const payload = [];
      for (const item of draft) {
        const start = normalizeTime24(item.start_time);
        const end = normalizeTime24(item.end_time);
        if (!isTime24(start) || !isTime24(end)) {
          state.error = "Inserisci gli orari nel formato 24 ore (HH:MM).";
          showError();
          return;
        }
        if (end <= start) {
          state.error = "L'orario di fine deve essere dopo l'inizio.";
          showError();
          return;
        }
        payload.push({ weekday: item.weekday, start_time: start, end_time: end });
      }
      try {
        state.error = "";
        await api.saveHours(payload);
        await loadAll();
        body.querySelector("#hours-notice")?.remove();
        const notice = document.createElement("p");
        notice.className = "notice";
        notice.id = "hours-notice";
        notice.textContent = "Salvataggio completato";
        body.insertBefore(notice, body.firstChild);
        setTimeout(() => notice.remove(), 4000);
      } catch (error) {
        state.error = error.message;
        showError();
      }
    });
    return;
  }

  body.innerHTML = `<p class="hint">${escapeHtml(privacyHint())}</p><div class="cards" id="conversation-list"></div>`;
  const list = body.querySelector("#conversation-list");
  if (!state.conversations.length) {
    list.innerHTML = `<p class="empty">Nessuna conversazione ancora. Usa la scheda Chat.</p>`;
  }
  for (const item of state.conversations) {
    const card = el(`
      <article class="item">
        <div>
          <h3>${escapeHtml(clientLabel(item))}</h3>
          <p>${escapeHtml(item.phone || item.display_code)} · ${escapeHtml(item.last_message || "Nessun messaggio")}</p>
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
      state.profileName = item.client_name || "";
      upsertContact({ phone: state.phone, name: item.client_name || "" });
      const phoneInput = document.querySelector("#phone-input");
      if (phoneInput) phoneInput.value = state.phone;
      renderContactSelect();
      state.tab = "chat";
      syncTabs();
      await refreshChat();
      renderChat();
      renderHandoverUi();
      showPanels();
    });
    list.append(card);
  }
}

function renderHandoverUi() {
  const banner = document.querySelector("#handover-banner");
  const operatorBox = document.querySelector("#operator-box");
  const handoverBtn = document.querySelector("#handover-toggle");
  const botBadge = document.querySelector("#bot-active-badge");
  if (!banner || !operatorBox) return;
  banner.hidden = !state.handover;
  operatorBox.hidden = !state.handover;
  if (botBadge) botBadge.hidden = state.handover;
  if (handoverBtn) {
    handoverBtn.textContent = state.handover ? "🤖 Riprendi bot" : "👤 Passa a operatrice";
    handoverBtn.style.color = state.handover ? "#27ae60" : "#f39c12";
  }
  const chat = document.querySelector("#chat");
  if (chat) chat.scrollTop = chat.scrollHeight;
}

function showPanels() {
  const chatPanel = document.querySelector("#chat-panel");
  const dashPanel = document.querySelector("#dash-panel");
  if (!chatPanel || !dashPanel) return;
  const chatActive = state.tab === "chat";
  chatPanel.hidden = !chatActive;
  dashPanel.hidden = chatActive;
}

function syncTabs() {
  document.querySelectorAll(".tabs button").forEach((button) => {
    button.classList.toggle("active", button.dataset.tab === state.tab);
  });
}

async function sendText(text) {
  state.error = "";
  if (!state.phone) {
    state.error = "Apri una chat con un numero prima di scrivere.";
    showError();
    return;
  }
  try {
    await api.inbound({ phone: state.phone, text, profile_name: state.profileName });
    await refreshChat();
    renderChat();
    renderHandoverUi();
    await refreshDashboard();
    if (state.tab !== "chat") renderDashboard();
    showError();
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
    if (state.tab !== "chat") renderDashboard();
    showError();
  } catch (error) {
    state.error = error.message;
    showError();
  }
}

function reminderSummary(result) {
  const sent = Number(result.sent || 0);
  const skipped = Number(result.skipped || 0);
  const failed = Number(result.failed || 0);
  if (sent === 0 && skipped === 0 && failed === 0) {
    return "Nessun promemoria da inviare in questo momento. Prenota un appuntamento per domani, oppure attendi la finestra di anticipo configurata.";
  }
  const parts = [];
  parts.push(sent === 1 ? "Inviato 1 promemoria." : `Inviati ${sent} promemoria.`);
  if (skipped) parts.push(skipped === 1 ? "1 saltato." : `${skipped} saltati.`);
  if (failed) parts.push(failed === 1 ? "1 non riuscito." : `${failed} non riusciti.`);
  return parts.join(" ");
}

async function sendDueReminders() {
  state.error = "";
  try {
    const result = await api.runReminders(true);
    state.reminderNotice = reminderSummary(result);
    await loadAll();
  } catch (error) {
    state.error = error.message;
    showError();
  }
}

function showError() {
  document.querySelectorAll(".error").forEach((node) => {
    node.textContent = state.error || "";
  });
}

async function loadAll() {
  try {
    await refreshChat();
    await refreshDashboard();
    renderChat();
    if (state.tab !== "chat") renderDashboard();
    renderAppointmentForm();
    renderHandoverUi();
    showPanels();
    syncTabs();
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
        <div class="topbar-actions">
          <button class="user-info" id="user-info" type="button"></button>
          <button class="ghost" id="guide-btn" type="button">Guida</button>
          <div class="mode-pill" id="mode-pill">Caricamento…</div>
          <button class="ghost" id="logout-btn" type="button">Esci</button>
        </div>
      </header>
      <nav class="tabs" aria-label="Sezioni della demo">
        ${TABS.map((tab) => `<button data-tab="${tab.id}" class="${tab.id === state.tab ? "active" : ""}" type="button">${tab.label}</button>`).join("")}
      </nav>
      <main class="layout">
        <section class="panel phone" id="chat-panel" hidden>
          <div class="phone-screen">
            <div class="wa-header">
              <strong>Assistente studio</strong>
              <span>Simulatore chat WhatsApp · nessun account Meta richiesto</span>
            </div>
            <div class="sim-controls sim-controls-phone">
              <select id="client-select" style="margin-right:8px"></select>
              <input id="phone-input" value="${state.phone}" placeholder="Numero cliente" />
              <button class="ghost" id="open-chat" type="button">Apri chat</button>
              <button class="ghost" id="clear-chat" type="button" style="color:#e74c3c">🗑️ Svuota chat</button>
              <button class="ghost" id="handover-toggle" type="button"></button>
            </div>
            <div class="sim-controls" id="preset-row" hidden>
              <select id="preset-phone"></select>
            </div>
            <p class="error" id="error" style="padding:0 12px"></p>
            <p class="badge warn" id="handover-banner" hidden style="margin:8px 12px">👤 Stai parlando con l'operatrice (umana). Il bot è in pausa.</p>
            <p class="badge" id="bot-active-badge" style="margin:8px 12px; background:#27ae60; color:white">🤖 Stai parlando con il BOT (automatico). Scrivi MENU per le opzioni.</p>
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
        <section class="panel dashboard" id="dash-panel" hidden>
          <p class="error dash-error"></p>
          <div class="dash-body" id="dash-body"></div>
        </section>
      </main>
    </div>
    <div id="tour-root" hidden>
      <div class="tour-shade" id="tour-shade"></div>
      <div class="tour-hole" id="tour-hole" hidden></div>
      <div id="tour-tooltip" class="tour-tooltip" role="dialog" aria-modal="true" aria-labelledby="tour-title">
        <div class="tour-tooltip-head">
          <strong id="tour-title"></strong>
          <button id="tour-close" type="button" aria-label="Chiudi la guida">×</button>
        </div>
        <p id="tour-text"></p>
        <div class="tour-footer">
          <span id="tour-counter"></span>
          <div class="tour-actions">
            <button id="tour-prev" type="button">Indietro</button>
            <button id="tour-skip" type="button">Salta</button>
            <button id="tour-next" type="button">Avanti</button>
          </div>
        </div>
      </div>
    </div>
  `;

  root.querySelector("#preset-phone").addEventListener("change", async (event) => {
    await openChatForPhone(event.target.value);
  });
  const clientSelect = root.querySelector("#client-select");
  if (clientSelect) {
    clientSelect.addEventListener("change", async (event) => {
      if (event.target.value) await openChatForPhone(event.target.value);
    });
  }
  const handoverToggle = root.querySelector("#handover-toggle");
  if (handoverToggle) {
    handoverToggle.addEventListener("click", async () => {
      if (!state.phone) {
        state.error = "Apri prima una chat con un cliente.";
        showError();
        return;
      }
      try {
        await api.handover(state.phone, !state.handover);
        await loadAll();
      } catch (error) {
        state.error = error.message;
        showError();
      }
    });
  }
  const clearChatBtn = root.querySelector("#clear-chat");
  if (clearChatBtn) {
    clearChatBtn.addEventListener("click", async () => {
      if (!state.phone) {
        state.error = "Apri prima una chat con un cliente.";
        showError();
        return;
      }
      if (confirm("Sicuro di voler svuotare la chat? I messaggi verranno eliminati definitivamente.")) {
        try {
          await api.clearMessages(state.phone);
          state.messages = [];
          renderChat();
          showError();
        } catch (error) {
          state.error = error.message;
          showError();
        }
      }
    });
  }
  root.querySelector("#open-chat").addEventListener("click", async () => {
    await openChatForPhone(root.querySelector("#phone-input").value);
  });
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
      await activateTab(button.dataset.tab);
    });
  });

  tourController = mountTour({
    root,
    getTab: () => state.tab,
    activateTab,
    userName: state.user?.nome || "",
  });
}

async function activateTab(tab) {
  state.tab = tab;
  if (VALID_TABS.has(tab)) localStorage.setItem("webapp_active_tab", tab);
  state.error = "";
  if (state.tab !== "agenda") state.appointmentForm = null;
  syncTabs();
  showPanels();
  showError();
  await loadAll();
}

function showUserName(user) {
  const userInfoEl = document.querySelector("#user-info");
  if (!userInfoEl) return;
  const fullName = [user?.nome, user?.cognome].filter(Boolean).join(" ").trim();
  userInfoEl.textContent = fullName;
}

function askMissingName(user) {
  if (!user?.needs_name) return Promise.resolve(user);
  return new Promise((resolve) => {
    const card = document.createElement("div");
    card.className = "profile-card";
    card.innerHTML = `
      <form>
        <strong>Come ti chiami?</strong>
        <p>Inserisci nome e cognome: compariranno in alto nella pagina.</p>
        <input name="nome" maxlength="80" required placeholder="Nome" />
        <input name="cognome" maxlength="80" required placeholder="Cognome" />
        <p class="error" id="profile-error"></p>
        <button class="primary" type="submit">Salva</button>
      </form>
    `;
    document.body.append(card);
    card.querySelector("form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      try {
        const updated = await api.updateProfile({
          nome: String(data.get("nome") || ""),
          cognome: String(data.get("cognome") || ""),
        });
        card.remove();
        resolve(updated);
      } catch (error) {
        card.querySelector("#profile-error").textContent = error.message;
      }
    });
  });
}

async function boot() {
  try {
    state.user = await api.me();
  } catch {
    clearSession();
    location.replace("/login.html");
    return;
  }
  state.user = await askMissingName(state.user);
  mount();
  showPanels();
  syncTabs();
  showUserName(state.user);
  document.querySelector("#user-info")?.addEventListener("click", () => {
    activateTab("settings");
  });
  const logoutBtn = document.querySelector("#logout-btn");
  logoutBtn?.addEventListener("click", async () => {
    try {
      await api.logout();
    } catch {
      // Anche se la sessione è già scaduta, si torna comunque all'accesso.
    }
    clearSession();
    location.replace("/login.html");
  });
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
    const presetPhone = normalizeDemoPhone(state.settings.demo_contact_phone || "");
    if (presetPhone) {
      const preset = {
        phone: presetPhone,
        name: state.settings.demo_contact_name || "",
      };
      upsertContact(preset);
      state.phone = preset.phone;
      state.profileName = preset.name;
      const input = document.querySelector("#phone-input");
      if (input) input.value = preset.phone;
    }
    renderContactSelect();
  } catch (error) {
    state.error = "Backend non raggiungibile. Avvia lo stack con Docker Compose.";
    showError();
  }
  if (state.phone) await loadAll();
  else renderChat();
  // Auto-refresh ogni 5 secondi per aggiornare gli status dei promemoria Twilio
  setInterval(async () => {
    if (state.tab === "agenda" || state.tab === "slots") {
      try {
        await refreshDashboard();
        if (state.tab !== "chat") renderDashboard();
      } catch {
        // Ignora errori di auto-refresh per non disturbare l'utente
      }
    }
  }, 5000);
  if (state.user?.first_login || !tourDismissed()) {
    await tourController?.startTour();
    if (state.user?.first_login) {
      try {
        await api.firstLoginDone();
        state.user.first_login = false;
      } catch {
        // Il tour resta usabile anche se il flag non si aggiorna.
      }
    }
  }
}

boot();

function renderSecurity(body) {
  body.innerHTML = securityPanelHtml(state.settings || {});
}

function renderSettings(body) {
  const user = state.user || {};
  body.innerHTML = `
    <div class="settings-panel">
      <section class="security-section">
        <h3>Il tuo account</h3>
        <form id="account-form" class="account-form">
          <label>Nome
            <input name="nome" maxlength="80" required minlength="2" value="${escapeHtml(user.nome || "")}" />
          </label>
          <label>Cognome
            <input name="cognome" maxlength="80" required minlength="2" value="${escapeHtml(user.cognome || "")}" />
          </label>
          <label>Email
            <input value="${escapeHtml(user.email || "")}" readonly />
          </label>
          <p class="error" id="account-error"></p>
          <p class="notice" id="account-notice" hidden></p>
          <button class="primary" type="submit">Salva nome</button>
        </form>
      </section>
      <section class="security-section">
        <h3>Cambia password</h3>
        <form id="change-password-form" class="account-form">
          <label>Password attuale
            <input name="current_password" type="password" autocomplete="current-password" required />
          </label>
          <label>Nuova password
            <input name="new_password" type="password" autocomplete="new-password" required minlength="8" />
          </label>
          <label>Conferma nuova password
            <input name="confirm_password" type="password" autocomplete="new-password" required minlength="8" />
          </label>
          <p class="error" id="change-password-error"></p>
          <p class="notice" id="change-password-notice" hidden></p>
          <button class="primary" type="submit">Cambia password</button>
        </form>
      </section>
      <section class="security-section">
        <h3>Elimina account</h3>
        <p>L'eliminazione è definitiva. Il tuo accesso viene cancellato e non si può recuperare. Appuntamenti, clienti e messaggi dello studio restano.</p>
        <button class="danger" id="delete-account" type="button">Elimina account</button>
        <form id="delete-account-form" class="account-form" hidden>
          <p>Per confermare, scrivi la password attuale.</p>
          <label>Password
            <input name="password" type="password" autocomplete="current-password" required />
          </label>
          <p class="error" id="delete-account-error"></p>
          <div class="account-actions">
            <button class="ghost" id="delete-account-cancel" type="button">Annulla</button>
            <button class="danger" type="submit">Elimina definitivamente</button>
          </div>
        </form>
      </section>
    </div>
  `;
  body.querySelector("#account-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const errorEl = body.querySelector("#account-error");
    const noticeEl = body.querySelector("#account-notice");
    errorEl.textContent = "";
    noticeEl.hidden = true;
    try {
      state.user = await api.updateProfile({
        nome: String(data.get("nome") || ""),
        cognome: String(data.get("cognome") || ""),
      });
      showUserName(state.user);
      noticeEl.hidden = false;
      noticeEl.textContent = "Nome aggiornato.";
    } catch (error) {
      errorEl.textContent = error.message;
    }
  });
  const changePasswordForm = body.querySelector("#change-password-form");
  changePasswordForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(changePasswordForm);
    const errorEl = body.querySelector("#change-password-error");
    const noticeEl = body.querySelector("#change-password-notice");
    errorEl.textContent = "";
    noticeEl.hidden = true;
    try {
      await api.changePassword({
        current_password: String(data.get("current_password") || ""),
        new_password: String(data.get("new_password") || ""),
        confirm_password: String(data.get("confirm_password") || ""),
      });
      changePasswordForm.reset();
      noticeEl.hidden = false;
      noticeEl.textContent = "Password cambiata con successo.";
    } catch (error) {
      errorEl.textContent = error.message;
    }
  });

  const deleteForm = body.querySelector("#delete-account-form");
  body.querySelector("#delete-account").addEventListener("click", () => {
    deleteForm.hidden = false;
    deleteForm.querySelector("input")?.focus();
  });
  body.querySelector("#delete-account-cancel").addEventListener("click", () => {
    deleteForm.hidden = true;
    deleteForm.reset();
    body.querySelector("#delete-account-error").textContent = "";
  });
  deleteForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const password = String(new FormData(deleteForm).get("password") || "");
    const errorEl = body.querySelector("#delete-account-error");
    errorEl.textContent = "";
    try {
      await api.deleteAccount(password);
      clearSession();
      location.replace("/login.html?account=deleted");
    } catch (error) {
      errorEl.textContent = error.message;
    }
  });
}

