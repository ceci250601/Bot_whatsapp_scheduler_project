async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    let detail = "Errore di rete";
    try {
      const body = await response.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      detail = await response.text();
    }
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

export const api = {
  settings: () => request("/api/settings"),
  services: () => request("/api/services"),
  updateService: (id, payload) =>
    request(`/api/services/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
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
  cancelAppointment: (id) => request(`/api/appointments/${id}/cancel`, { method: "POST" }),
  slots: (serviceId, day) => request(`/api/slots?service_id=${serviceId}&day=${day}`),
  conversations: () => request("/api/conversations"),
  session: (phone) => request(`/api/demo/session/${phone}`),
  messages: (phone) => request(`/api/conversations/${phone}/messages`),
  inbound: (payload) => request("/api/demo/inbound", { method: "POST", body: JSON.stringify(payload) }),
  operator: (phone, text) =>
    request(`/api/demo/operator/${phone}`, { method: "POST", body: JSON.stringify({ text }) }),
  handover: (phone, active) =>
    request(`/api/conversations/${phone}/handover`, {
      method: "POST",
      body: JSON.stringify({ active }),
    }),
};
