function formatDetail(detail) {
  if (!detail) return "Errore di rete";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item.msg === "string") return item.msg;
        return JSON.stringify(item);
      })
      .join(" ");
  }
  return JSON.stringify(detail);
}

export function authToken() {
  try {
    return localStorage.getItem("auth_token") || "";
  } catch {
    return "";
  }
}

export function clearSession() {
  try {
    localStorage.removeItem("auth_token");
    localStorage.removeItem("user");
    localStorage.removeItem("first_login");
  } catch {
    // La pagina di accesso resta raggiungibile anche senza memoria locale.
  }
}

async function request(path, options = {}) {
  const token = authToken();
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
    ...options,
  });
  if (response.status === 401 && !path.startsWith("/api/auth/login") && !path.startsWith("/api/auth/register")) {
    clearSession();
    if (!location.pathname.endsWith("/login.html")) location.replace("/login.html");
  }
  if (!response.ok) {
    let detail = "Errore di rete";
    const text = await response.text();
    try {
      const body = JSON.parse(text);
      detail = formatDetail(body.detail || body);
    } catch {
      detail = text || "Errore di rete";
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  if (response.status === 204) return null;
  return response.json();
}

export const api = {
  me: () => request("/api/auth/me"),
  updateProfile: (payload) => request("/api/auth/me", { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAccount: (password) => request("/api/auth/me", { method: "DELETE", body: JSON.stringify({ password }) }),
  changePassword: (payload) => request("/api/auth/change-password", { method: "POST", body: JSON.stringify(payload) }),
  logout: () => request("/api/auth/logout", { method: "POST" }),
  firstLoginDone: () => request("/api/auth/first-login-done", { method: "POST" }),
  settings: () => request("/api/settings"),
  demoContact: (phone) => request(`/api/demo/contact?phone=${encodeURIComponent(phone)}`),
  services: () => request("/api/services"),
  createService: (payload) =>
    request("/api/services", { method: "POST", body: JSON.stringify(payload) }),
  updateService: (id, payload) =>
    request(`/api/services/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteService: (id) => request(`/api/services/${id}`, { method: "DELETE" }),
  hours: () => request("/api/working-hours"),
  saveHours: (payload) =>
    request("/api/working-hours", { method: "PUT", body: JSON.stringify(payload) }),
  appointments: (params = {}) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") query.set(key, value);
    });
    const suffix = query.toString() ? `?${query.toString()}` : "";
    return request(`/api/appointments${suffix}`);
  },
  agenda: (params = {}) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") query.set(key, value);
    });
    const suffix = query.toString() ? `?${query.toString()}` : "";
    return request(`/api/agenda${suffix}`);
  },
  createAppointment: (payload) =>
    request("/api/appointments", { method: "POST", body: JSON.stringify(payload) }),
  updateAppointment: (id, payload) =>
    request(`/api/appointments/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAppointment: (id) => request(`/api/appointments/${id}`, { method: "DELETE" }),
  sendAppointmentReminder: (id) => request(`/api/appointments/${id}/reminder`, { method: "POST" }),
  cancelAppointment: (id) => request(`/api/appointments/${id}/cancel`, { method: "POST" }),
  slots: (serviceId, day) => request(`/api/slots?service_id=${serviceId}&day=${day}`),
  availability: (serviceId, day, startAt, excludeAppointmentId) => {
    const query = new URLSearchParams({ service_id: String(serviceId), day });
    if (startAt) query.set("start_at", startAt);
    if (excludeAppointmentId) query.set("exclude_appointment_id", String(excludeAppointmentId));
    return request(`/api/availability?${query.toString()}`);
  },
  conversations: () => request("/api/conversations"),
  session: (phone) => request(`/api/demo/session/${phone}`),
  messages: (phone) => request(`/api/conversations/${phone}/messages`),
  inbound: (payload) => request("/api/demo/inbound", { method: "POST", body: JSON.stringify(payload) }),
  clearMessages: (phone) => request(`/api/conversations/${encodeURIComponent(phone)}/messages`, { method: "DELETE" }),
  operator: (phone, text) =>
    request(`/api/demo/operator/${phone}`, { method: "POST", body: JSON.stringify({ text }) }),
  handover: (phone, active) =>
    request(`/api/conversations/${phone}/handover`, {
      method: "POST",
      body: JSON.stringify({ active }),
    }),
  runReminders: (includeTomorrow = true) =>
    request(`/api/reminders/run?include_tomorrow=${includeTomorrow ? "true" : "false"}`, { method: "POST" }),
};
