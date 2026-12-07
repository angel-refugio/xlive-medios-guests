// Filtros del buscador: se guardan en la URL (se pueden compartir y el botón Atrás funciona).
export const SCOPES = [
  { value: "reviewed", label: "Revisados" },
  { value: "unreviewed", label: "Sin revisar" },
  { value: "both", label: "Ambos" },
];

// Vista de resultados: una tarjeta por invitado o una por video.
export const VIEWS = [
  { value: "guests", label: "Por invitado", noun: "invitados", endpoint: "/search/guests" },
  { value: "videos", label: "Por video", noun: "videos", endpoint: "/search/videos" },
  { value: "hosts", label: "Por conductor", noun: "videos", endpoint: "/search/by-host" },
];

// "Sin salir hace": invitados que llevan este tiempo o más sin una participación revisada (solo por invitado).
export const NOT_SEEN_OPTIONS = [
  { value: "6", label: "6 meses o más" },
  { value: "12", label: "12 meses o más" },
  { value: "24", label: "24 meses o más" },
];

// "Datos que faltan": fichas por completar. Basta con que falte uno de los elegidos (solo por invitado).
export const MISSING_OPTIONS = [
  { id: "category", name: "Tipo de talento" },
  { id: "age", name: "Edad" },
  { id: "borough", name: "Alcaldía" },
  { id: "contact", name: "Contacto" },
];

// Texto de la insignia de re-contacto (el color no es lo único que informa).
export const RECONTACT_LABELS = {
  recent: "Reciente",
  amber: "6 meses o más sin salir",
  red: "12 meses o más sin salir",
};

export function monthsText(months) {
  if (months <= 0) return "este mes";
  return months === 1 ? "hace 1 mes" : `hace ${months} meses`;
}

const numbers = (values) => values.map(Number).filter((n) => Number.isInteger(n) && n > 0);

// Lee los filtros de la URL; lo que no se entiende se ignora (alcance por defecto: revisados).
export function readFilters(params) {
  const scope = params.get("scope");
  const hasContacts = params.get("has_contacts");
  const notSeen = params.get("not_seen_months");
  return {
    view: VIEWS.some((v) => v.value === params.get("view")) ? params.get("view") : "guests",
    host_id: numbers(params.getAll("host_id"))[0] ?? "",
    scope: SCOPES.some((s) => s.value === scope) ? scope : "reviewed",
    q: params.get("q") || "",
    category_ids: numbers(params.getAll("category_ids")),
    program_ids: numbers(params.getAll("program_ids")),
    has_contacts: hasContacts === "true" || hasContacts === "false" ? hasContacts : "",
    contact_type_ids: numbers(params.getAll("contact_type_ids")),
    published_from: params.get("published_from") || "",
    published_to: params.get("published_to") || "",
    not_seen_months: NOT_SEEN_OPTIONS.some((o) => o.value === notSeen) ? notSeen : "",
    missing: [...new Set(params.getAll("missing"))].filter((v) => MISSING_OPTIONS.some((o) => o.id === v)),
    page: Math.max(1, Number(params.get("page")) || 1),
  };
}

// Cuántos filtros (sin contar el alcance) hay activos: se muestra en el botón del celular.
export function activeFilterCount(filters) {
  return [
    filters.q,
    filters.category_ids.length,
    filters.program_ids.length,
    filters.has_contacts,
    filters.contact_type_ids.length,
    filters.published_from,
    filters.published_to,
    // "Sin salir hace" solo existe en la vista por invitado.
    filters.view === "videos" ? "" : filters.not_seen_months,
    filters.view === "videos" ? 0 : filters.missing?.length || 0,
  ].filter(Boolean).length;
}

// Filtros tal como los espera POST /export/search (los mismos de la búsqueda, con tipos reales).
export function toExportFilters(filters) {
  if (filters.view === "hosts") {
    return {
      scope: filters.scope,
      host_id: filters.host_id,
      program_ids: filters.program_ids,
      published_from: filters.published_from || null,
      published_to: filters.published_to || null,
    };
  }
  return {
    scope: filters.scope,
    q: filters.q || null,
    category_ids: filters.category_ids,
    program_ids: filters.program_ids,
    has_contacts: filters.has_contacts === "" ? null : filters.has_contacts === "true",
    contact_type_ids: filters.contact_type_ids,
    published_from: filters.published_from || null,
    published_to: filters.published_to || null,
    ...(filters.not_seen_months ? { not_seen_months: Number(filters.not_seen_months) } : {}),
    ...(filters.missing?.length ? { missing: filters.missing } : {}),
  };
}

// Copia de la URL actual con los cambios; al cambiar un filtro se vuelve a la página 1.
export function withChanges(params, changes) {
  const next = new URLSearchParams(params);
  Object.entries({ page: 1, ...changes }).forEach(([key, value]) => {
    next.delete(key);
    const values = Array.isArray(value) ? value : [value];
    values.forEach((v) => {
      if (v === "" || v === null || v === undefined) return;
      if (key === "page" && Number(v) === 1) return;
      if (key === "scope" && v === "reviewed") return;
      if (key === "view" && v === "guests") return;
      next.append(key, String(v));
    });
  });
  return next;
}
