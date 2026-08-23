export function formatScoreSafe(value: unknown, digits = 4): string {
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) {
    return (0).toFixed(digits);
  }
  return num.toFixed(digits);
}

export function formatNumberSafe(value: unknown, fallback = "0"): string {
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) {
    return fallback;
  }
  return new Intl.NumberFormat("vi-VN").format(num);
}

export function formatVnd(amount: unknown): string {
  const num = typeof amount === "number" ? amount : Number(amount);
  if (!Number.isFinite(num)) {
    return "0 đ";
  }
  return `${new Intl.NumberFormat("vi-VN").format(Math.round(num))} đ`;
}

export function formatLatencyMs(ms: unknown): string {
  const num = typeof ms === "number" ? ms : Number(ms);
  if (!Number.isFinite(num)) {
    return "0.0 ms";
  }
  return `${num.toFixed(1)} ms`;
}

export function formatDateTimeVi(iso: string | null | undefined): string {
  if (!iso) {
    return "--";
  }
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(parsed);
}

export function formatDateVi(dateStr: string | null | undefined): string {
  if (!dateStr) {
    return "--";
  }
  const parts = dateStr.split("-");
  if (parts.length === 3) {
    return `${parts[2]}/${parts[1]}/${parts[0]}`;
  }
  return dateStr;
}
