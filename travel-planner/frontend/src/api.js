// All calls to the backend live here, so components never build URLs or handle tokens themselves.
const BASE = import.meta.env.VITE_API_URL || "";

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export const getToken = () => localStorage.getItem("token");
export const setToken = (token) => (token ? localStorage.setItem("token", token) : localStorage.removeItem("token"));

// FastAPI sends validation problems as a list; turn it into one readable sentence.
export function readableError(detail) {
  if (!detail) return "Something went wrong";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => `${(d.loc || []).slice(1).join(" > ") || "input"}: ${String(d.msg).replace("Value error, ", "")}`)
      .join("; ");
  }
  return JSON.stringify(detail);
}

async function request(path, { method = "GET", body } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (getToken()) headers.Authorization = `Bearer ${getToken()}`;
  let response;
  try {
    response = await fetch(`${BASE}/api${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running?", 0);
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(readableError(data.detail), response.status);
  return data;
}

export const api = {
  register: (body) => request("/auth/register", { method: "POST", body }),
  login: (body) => request("/auth/login", { method: "POST", body }),
  me: () => request("/auth/me"),
  status: () => request("/system/status"),
  preferences: () => request("/preferences"),
  savePreferences: (defaults) => request("/preferences", { method: "PUT", body: { defaults } }),
  trips: () => request("/trips"),
  createTrip: (body) => request("/trips", { method: "POST", body }),
  trip: (id) => request(`/trips/${id}`),
  editTrip: (id, body) => request(`/trips/${id}`, { method: "PUT", body }),
  deleteTrip: (id) => request(`/trips/${id}`, { method: "DELETE" }),
  tripVersion: (id, n) => request(`/trips/${id}/versions/${n}`),
  versions: (id) => request(`/trips/${id}/versions`),
  changes: (id) => request(`/trips/${id}/changes`),
  messages: (id) => request(`/trips/${id}/messages`),
  chat: (id, message) => request(`/trips/${id}/chat`, { method: "POST", body: { message } }),
  runs: (id) => request(`/trips/${id}/runs`),
  evaluation: (id) => request(`/trips/${id}/evaluation`),
  approvals: (id) => request(`/trips/${id}/approvals`),
  requestApproval: (id) => request(`/trips/${id}/approvals`, { method: "POST" }),
  decide: (approvalId, body) => request(`/approvals/${approvalId}/decision`, { method: "POST", body }),
};
