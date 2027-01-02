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
    return "WhatsApp Business ufficiale dello studio, con firma dei messaggi verificata.";
  }
  return "Modalità di prova: la chat resta in questa pagina e non usa un account WhatsApp vero.";
}

export function securityCards(settings = {}) {
  const privacyOn = settings.privacy_minimal_db !== false;
  const remindersOn = settings.reminders_enabled !== false;
  const hours = Number(settings.reminder_hours_before);
  const hoursLabel = Number.isFinite(hours) && hours > 0 ? hours : 20;
  const insecure = Boolean(settings.insecure_defaults);
  const googleOn = Boolean(settings.google_calendar_enabled);

  return [
    {
      title: "Rubrica e contatti",
      status: "Sul telefono",
      text: "Nomi e numeri delle clienti stanno nella rubrica del telefono. La webapp li mostra per comodità, ma non li salva sul database del server.",
    },
    {
      title: "Appuntamenti",
      status: "Sul calendario",
      text: "Gli appuntamenti vengono salvati sul calendario del telefono. La webapp li mostra per vederli e gestirli, ma il calendario è la fonte principale.",
    },
    {
      title: "Privacy dei dati",
      status: privacyOn ? "Attiva" : "Disattivata",
      text: privacyOn
        ? "La privacy è attiva: sul server non restano nome e numero in chiaro. I numeri sono salvati come hash HMAC-SHA256 e in agenda compare un codice anonimo, per esempio Cliente #A3F9."
        : "La privacy non è attiva: nome e numero delle clienti restano in chiaro sul server.",
    },
    {
      title: "Messaggi e chat",
      status: privacyOn ? "Oscurati" : "In chiaro",
      text: privacyOn
        ? "I messaggi salvati nel database non contengono nome o numero: al posto dei dati personali compaiono diciture come [nome cliente] o [numero]. La cronologia si può cancellare dalla scheda Chat."
        : "I messaggi sono salvati in chiaro nel database.",
    },
    {
      title: "Google Calendar",
      status: googleOn ? "Attivo" : "Spento",
      text: googleOn
        ? "Il calendario Google è attivo: agenda e conversazioni leggono al volo il nome della cliente dall'evento, senza salvarlo sul server."
        : "Il calendario Google è spento. Per la prova si usano dati sintetici. Il codice è pronto per activarlo in futuro.",
    },
    {
      title: "Promemoria",
      status: remindersOn ? "Attivi" : "Spenti",
      text: remindersOn
        ? `I promemoria automatici sono accesi. Partono circa ${hoursLabel} ore prima dell'appuntamento, una sola volta. Se non c'è un numero recapitabile, il sistema salta l'invio senza segnare il promemoria come inviato.`
        : "I promemoria automatici sono spenti. Nessun messaggio parte da solo.",
    },
    {
      title: "Collegamento WhatsApp",
      status: settings.whatsapp_mode === "cloud_api" ? "Ufficiale" : "Prova",
      text: whatsappModeText(settings.whatsapp_mode),
    },
    {
      title: "File .env e chiavi",
      status: insecure ? "Da controllare" : "Sicuro",
      text: insecure
        ? "Alcune chiavi predefinite vanno cambiate prima dell'uso reale. Chiedi a chi gestisce il server di aggiornare il file .env."
        : "Il file .env contiene le chiavi configurate in modo sicuro. Il pepper per la privacy è stato generato in modo casuale e definitivo.",
    },
    {
      title: "Backup",
      status: "Copia di sicurezza",
      text: "Una copia dei dati può essere fatta da chi gestisce il server con un comando automatico. I backup più vecchi di 7 giorni vengono eliminati da soli. Non serve fare nulla da questa pagina.",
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
      <p class="hint">Qui vedi, in parole semplici, come è messa la sicurezza dello studio. Non serve cambiare nulla da questa pagina: le impostazioni tecniche stanno nel file di configurazione del server.</p>
      ${cards}
    </div>
  `;
}
