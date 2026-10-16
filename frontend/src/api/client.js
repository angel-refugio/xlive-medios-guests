// Cliente HTTP de la API: token JWT, errores legibles y manejo de sesión expirada (401).
const BASE_URL = "/api";
const TOKEN_KEY = "xlive_token";

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

let onUnauthorized = null;

// AuthProvider registra aquí qué hacer cuando la API responde 401 con una sesión activa.
export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

// localStorage puede fallar (modo privado, datos bloqueados): la app sigue sin persistir la sesión.
export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch (err) {
    console.error("[api.client.setToken] No se pudo guardar la sesión:", err);
  }
}

export function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch (err) {
    console.error("[api.client.clearToken] No se pudo borrar la sesión:", err);
  }
}

// FastAPI responde `detail` como texto, o como lista de errores de validación (422).
export function messageFromDetail(detail, status) {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((e) => {
        const campo = (e.loc || []).filter((p) => p !== "body").join(".");
        return campo ? `${campo}: ${e.msg}` : e.msg;
      })
      .join("; ");
  }
  return `Error HTTP ${status}`;
}

function buildUrl(path, params) {
  const query = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    // Una lista se envía repetida (?ids=1&ids=2), como espera FastAPI.
    const values = Array.isArray(value) ? value : [value];
    values.forEach((v) => {
      if (v !== undefined && v !== null && v !== "") query.append(key, String(v));
    });
  });
  const qs = query.toString();
  return `${BASE_URL}${path}${qs ? `?${qs}` : ""}`;
}

export async function request(path, { method = "GET", body, params, auth = true } = {}) {
  const headers = {};
  const token = auth ? getToken() : null;
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let res;
  try {
    res = await fetch(buildUrl(path, params), {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    console.error(`[api.client.request] Falló la conexión (${method} ${path}):`, err);
    throw new ApiError("No se pudo conectar con el servidor", 0);
  }

  if (res.status === 204) return null;

  let data = null;
  try {
    data = await res.json();
  } catch {
    // Respuesta sin JSON: se usa el mensaje genérico por código HTTP.
  }

  if (!res.ok) throw await failure(res, data, token, `${method} ${path}`);
  return data;
}

// Error legible de una respuesta fallida; un 401 con sesión activa la cierra.
async function failure(res, data, token, what) {
  if (res.status === 401 && token) {
    clearToken();
    if (onUnauthorized) onUnauthorized();
  }
  const message = messageFromDetail(data?.detail, res.status);
  console.error(`[api.client.request] ${what} → ${res.status}: ${message}`);
  return new ApiError(message, res.status);
}

// Nombre de archivo de un encabezado Content-Disposition (attachment; filename="x.csv").
export function filenameFromDisposition(header, fallback = "exportacion") {
  const match = /filename="?([^";]+)"?/i.exec(header || "");
  return match ? match[1] : fallback;
}

// POST que responde un archivo (exportaciones). Devuelve { blob, filename }; los errores llegan como
// ApiError con el mensaje del servidor (p. ej. 403 "Contraseña incorrecta").
export async function download(path, body) {
  const token = getToken();
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  let res;
  try {
    res = await fetch(buildUrl(path), { method: "POST", headers, body: JSON.stringify(body) });
  } catch (err) {
    console.error(`[api.client.download] Falló la conexión (POST ${path}):`, err);
    throw new ApiError("No se pudo conectar con el servidor", 0);
  }
  if (!res.ok) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      // Sin JSON: mensaje genérico por código HTTP.
    }
    throw await failure(res, data, token, `POST ${path}`);
  }
  return { blob: await res.blob(), filename: filenameFromDisposition(res.headers?.get("Content-Disposition")) };
}

export const api = {
  get: (path, params) => request(path, { params }),
  post: (path, body) => request(path, { method: "POST", body }),
  put: (path, body) => request(path, { method: "PUT", body }),
  patch: (path, body) => request(path, { method: "PATCH", body }),
  // Los borrados de la API exigen confirm=true; la UI debe pedir confirmación antes de llamar.
  // Descarga de archivos; la contraseña va en el cuerpo, nunca en la URL.
  download: (path, body) => download(path, body),
  del: (path) => request(path, { method: "DELETE", params: { confirm: true } }),
};

export async function login(username, password) {
  const data = await request("/auth/login", {
    method: "POST",
    body: { username, password },
    auth: false,
  });
  setToken(data.access_token);
}
