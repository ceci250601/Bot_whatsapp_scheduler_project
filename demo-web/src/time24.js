const TIME24_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

function pad2(value) {
  return String(value).padStart(2, "0");
}

export function isTime24(value) {
  return TIME24_RE.test(String(value || "").trim());
}

export function normalizeTime24(value) {
  const raw = String(value || "").trim();
  if (isTime24(raw)) return raw;
  const sliced = raw.slice(0, 5);
  return isTime24(sliced) ? sliced : "";
}

export function splitTime24(value) {
  const normalized = normalizeTime24(value);
  if (!normalized) return { hour: "", minute: "" };
  const [hour, minute] = normalized.split(":");
  return { hour, minute };
}

export function joinTime24(hour, minute) {
  if (hour === "" || minute === "" || hour == null || minute == null) return "";
  const hourNum = Number(hour);
  const minuteNum = Number(minute);
  if (!Number.isInteger(hourNum) || !Number.isInteger(minuteNum)) return "";
  if (hourNum < 0 || hourNum > 23 || minuteNum < 0 || minuteNum > 59) return "";
  return `${pad2(hourNum)}:${pad2(minuteNum)}`;
}

function optionList(count, selected) {
  const items = [`<option value="">--</option>`];
  for (let index = 0; index < count; index += 1) {
    const value = pad2(index);
    items.push(`<option value="${value}" ${value === selected ? "selected" : ""}>${value}</option>`);
  }
  return items.join("");
}

export function time24FieldHtml({
  name = "",
  value = "",
  required = false,
  hourLabel = "Ora (00–23)",
  minuteLabel = "Minuti (00–59)",
} = {}) {
  const { hour, minute } = splitTime24(value);
  const hidden = name
    ? `<input type="hidden" name="${name}" value="${joinTime24(hour, minute)}" />`
    : "";
  return `
    <div class="time24" data-time24>
      <select class="time24-hour" aria-label="${hourLabel}" ${required ? "required" : ""}>
        ${optionList(24, hour)}
      </select>
      <span class="time24-sep" aria-hidden="true">:</span>
      <select class="time24-minute" aria-label="${minuteLabel}" ${required ? "required" : ""}>
        ${optionList(60, minute)}
      </select>
      ${hidden}
    </div>
  `;
}

export function readTime24(root) {
  if (!root) return "";
  const host = root.matches?.("[data-time24]") ? root : root.querySelector("[data-time24]");
  if (!host) return "";
  return joinTime24(
    host.querySelector(".time24-hour")?.value || "",
    host.querySelector(".time24-minute")?.value || "",
  );
}

export function bindTime24(root, onChange, { emitInitial = false } = {}) {
  if (!root) return () => "";
  const host = root.matches?.("[data-time24]") ? root : root.querySelector("[data-time24]");
  if (!host) return () => "";
  const sync = (emit = true) => {
    const value = readTime24(host);
    const hidden = host.querySelector('input[type="hidden"]');
    if (hidden) hidden.value = value;
    if (emit) onChange?.(value);
    return value;
  };
  host.querySelectorAll("select").forEach((select) => {
    select.addEventListener("change", () => sync(true));
    select.addEventListener("input", () => sync(true));
  });
  sync(emitInitial);
  return () => sync(false);
}
