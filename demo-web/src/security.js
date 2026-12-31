function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function whatsappModeText(mode) {
  if (mode === "twilio_sandbox") {
    return "Collegamento di prova con Twilio. Serve solo per i test dal telefono.";
  }
  if (mode === "cloud_api") {
    return "WhatsApp Business ufficiale dello studio.";
  }
  return "Modalità di prova: la chat resta in questa pagina e non usa un account WhatsApp vero.";
}

export function securityCards(settings = {}) {
  const privacyOn = settings.privacy_minimal_db !== false;
  const remindersOn = settings.reminders_enabled !== false;
  const hours = Number(settings.reminder_hours_before);
  const hoursLabel = Number.isFinite(hours) && hours > 0 ? hours : 20;
  const insecure = Boolean(settings.insecure_defaults);

  return [
    {
      title: "I dati delle clienti",
      status: privacyOn ? "Protetti" : "Visibili",
      text: privacyOn
        ? "Sul server non restano nome e numero in chiaro. In agenda compare un codice, per esempio Cliente #A3F9."
        : "Sul server restano nome e numero delle clienti, e la dashboard li mostra.",
    },
    {
      title: "Promemoria",
      status: remindersOn ? "Attivi" : "Spenti",
      text: remindersOn
        ? `I promemoria automatici sono accesi. Partono circa ${hoursLabel} ore prima dell'appuntamento, una sola volta.`
        : "I promemoria automatici sono spenti. Nessun messaggio parte da solo.",
    },
    {
      title: "Collegamento WhatsApp",
      status: settings.whatsapp_mode === "cloud_api" ? "Ufficiale" : "Prova",
      text: whatsappModeText(settings.whatsapp_mode),
    },
    {
      title: "Password e chiavi",
      status: insecure ? "Da cambiare" : "Tutto a posto",
      text: insecure
        ? "Configurazione di prova: chiedi a chi gestisce il server di cambiare le password prima dell'uso reale."
        : "Tutto a posto.",
    },
    {
      title: "Backup",
      status: "Copia di sicurezza",
      text: "Una copia dei dati può essere fatta da chi gestisce il server. Non serve farlo da questa pagina.",
    },
  ];
}

export function securityPanelHtml(settings = {}) {
  const cards = securityCards(settings)
    .map(
      (card) => `
        <section class="security-section">
          <div class="security-heading">
            <h3>${escapeHtml(card.title)}</h3>
            <span class="badge">${escapeHtml(card.status)}</span>
          </div>
          <p>${escapeHtml(card.text)}</p>
        </section>
      `,
    )
    .join("");
  return `
    <div class="security-panel">
      <p class="hint">Qui vedi, in parole semplici, come è messo lo studio. Non serve cambiare nulla da questa pagina.</p>
      ${cards}
    </div>
  `;
}
