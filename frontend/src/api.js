const TOKEN_KEY = "support_agent_token";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

async function parseErrorDetail(res) {
  try {
    const data = await res.json();
    if (typeof data?.detail === "string") {
      return data.detail;
    }
    if (Array.isArray(data?.detail) && data.detail.length > 0) {
      return data.detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
    }
  } catch {
    // Ignore JSON parse errors
  }
  return `Request failed (${res.status})`;
}

async function apiFetch(path, options = {}, { skipAuthRedirect = false } = {}) {
  const token = getToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`/api${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401 && !skipAuthRedirect) {
    clearToken();
    if (unauthorizedHandler) {
      unauthorizedHandler("Your session has expired. Please log in again.");
    }
    throw new Error("Unauthorized");
  }

  if (!res.ok) {
    throw new Error(await parseErrorDetail(res));
  }

  return res.json();
}

export async function login(email, password) {
  return apiFetch(
    "/auth/login",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    },
    { skipAuthRedirect: true }
  );
}

export async function logout() {
  try {
    await apiFetch("/auth/logout", { method: "POST" }, { skipAuthRedirect: true });
  } finally {
    clearToken();
  }
}

export async function getMe() {
  return apiFetch("/auth/me");
}

export async function uploadDocument(file, allowedRoles) {
  const formData = new FormData();
  formData.append("file", file);
  for (const role of allowedRoles) {
    formData.append("allowed_roles", role);
  }
  return apiFetch("/documents/upload", {
    method: "POST",
    body: formData,
  });
}

export async function listDocuments() {
  return apiFetch("/documents");
}

export async function askQuestion(question) {
  return apiFetch("/chat/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
}

export async function confirmAction(actionId) {
  return apiFetch("/chat/confirm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action_id: actionId }),
  });
}

export async function cancelAction(actionId) {
  return apiFetch("/chat/cancel", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action_id: actionId }),
  });
}

export async function getMyTickets() {
  return apiFetch("/tickets");
}

export async function getMyLeave() {
  return apiFetch("/leave");
}

export async function getPendingApprovals() {
  return apiFetch("/approvals/pending");
}

export async function decideApproval(requestId, decision, note = "") {
  return apiFetch(`/approvals/${requestId}/decide`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, note: note || null }),
  });
}
