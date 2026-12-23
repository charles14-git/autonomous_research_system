// HTTP client for the panel. All routes are relative to the same local server.
async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  let body = options.body;
  if (body && typeof body !== "string") {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, { ...options, headers, body, cache: "no-store" });
  } catch (error) {
    throw new Error("Could not connect to the local server. Is the panel running?");
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    let detail = data?.detail ?? data?.error ?? `Error HTTP ${response.status}`;
    if (Array.isArray(detail)) detail = detail.map((item) => item.msg || JSON.stringify(item)).join(" · ");
    if (typeof detail !== "string") detail = JSON.stringify(detail);
    throw new Error(detail);
  }
  return data;
}

export const api = {
  health: () => request("/api/health"),
  overview: () => request("/api/overview"),
  reports: () => request("/api/reports"),
  report: (folder) => request(`/api/reports/${encodeURIComponent(folder)}`),
  transcript: (folder) => request(`/api/reports/${encodeURIComponent(folder)}/transcript`),
  deleteReport: (folder) => request(`/api/reports/${encodeURIComponent(folder)}`, { method: "DELETE" }),
  analyze: (payload) => request("/api/analyze", { method: "POST", body: payload }),
  audit: (payload) => request("/api/audits", { method: "POST", body: payload }),
  verify: (folder, payload = {}) =>
    request(`/api/reports/${encodeURIComponent(folder)}/verify`, { method: "POST", body: payload }),
  memory: () => request("/api/memory"),
  adoptions: () => request("/api/adoptions"),
  adoption: (folder, ideaId) =>
    request(`/api/adoptions/${encodeURIComponent(folder)}/${encodeURIComponent(ideaId)}`),
  saveAdoption: (folder, ideaId, payload) =>
    request(`/api/adoptions/${encodeURIComponent(folder)}/${encodeURIComponent(ideaId)}`, {
      method: "PUT",
      body: payload,
    }),
  decisions: () => request("/api/decisions"),
  setDecision: (folder, ideaId, status) =>
    request(`/api/decisions/${encodeURIComponent(folder)}/${encodeURIComponent(ideaId)}`, {
      method: "PUT",
      body: { status },
    }),
  inbox: () => request("/api/inbox"),
  addInbox: (urls, profileId = null) =>
    request("/api/inbox", { method: "POST", body: profileId ? { urls, profile_id: profileId } : { urls } }),
  removeInboxItem: (itemId) => request(`/api/inbox/${encodeURIComponent(itemId)}`, { method: "DELETE" }),
  pauseInbox: (paused) => request("/api/inbox/pause", { method: "POST", body: { paused } }),
  retryInbox: () => request("/api/inbox/retry", { method: "POST" }),
  clearInboxFinished: () => request("/api/inbox/clear-finished", { method: "POST" }),
  jobs: () => request("/api/jobs"),
  job: (jobId) => request(`/api/jobs/${encodeURIComponent(jobId)}`),
  profiles: () => request("/api/profiles"),
  profile: (profileId = "") =>
    request(`/api/profile${profileId ? `?profile_id=${encodeURIComponent(profileId)}` : ""}`),
  saveProfile: (profile) => request("/api/profile", { method: "PUT", body: profile }),
  createProfile: (payload) => request("/api/profiles", { method: "POST", body: payload }),
  updateProfile: (profileId, profile) =>
    request(`/api/profiles/${encodeURIComponent(profileId)}`, { method: "PUT", body: profile }),
  deleteProfile: (profileId) =>
    request(`/api/profiles/${encodeURIComponent(profileId)}`, { method: "DELETE" }),
  activateProfile: (profileId) =>
    request(`/api/profiles/${encodeURIComponent(profileId)}/activate`, { method: "POST" }),
  config: () => request("/api/config"),
  saveConfig: (config) => request("/api/config", { method: "PUT", body: config }),
  saveOpenRouterKey: (apiKey) =>
    request("/api/config/openrouter-key", { method: "PUT", body: { api_key: apiKey } }),
  models: (q = "", limit = 1000) => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (limit) params.set("limit", String(limit));
    const query = params.toString();
    return request(`/api/models${query ? `?${query}` : ""}`);
  },
  downloadUrl: (folder, kind) =>
    `/api/reports/${encodeURIComponent(folder)}/download/${encodeURIComponent(kind)}`,
  frameUrl: (folder, filename) =>
    `/api/reports/${encodeURIComponent(folder)}/frames/${encodeURIComponent(filename)}`,
};
