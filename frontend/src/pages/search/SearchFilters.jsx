import { useEffect, useState } from "react";
import { MISSING_OPTIONS, NOT_SEEN_OPTIONS } from "./filters.js";

// Lista de casillas para un filtro de varias opciones (basta con una: "cualquiera").
function CheckList({ legend, items, selected, onChange, loading, error }) {
  const toggle = (id) =>
    onChange(selected.includes(id) ? selected.filter((n) => n !== id) : [...selected, id]);
  return (
    <fieldset className="filter-group">
      <legend>{legend}</legend>
      {loading && <p className="muted">Cargando…</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!loading && !error && items.length === 0 && <p className="muted">Sin opciones</p>}
      <div className="filter-options">
        {items.map((item) => (
          <label key={item.id} className="check">
            <input type="checkbox" checked={selected.includes(item.id)} onChange={() => toggle(item.id)} />
            {item.name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

// Panel de filtros: a la izquierda y fijo en pantallas grandes; panel que se abre en celular.
export default function SearchFilters({ filters, onChange, onClear, catalogs, open, onClose }) {
  // El texto se aplica con Enter o con el botón, para no consultar en cada tecla.
  const [text, setText] = useState(filters.q);
  useEffect(() => setText(filters.q), [filters.q]);

  const submitText = (event) => {
    event.preventDefault();
    onChange({ q: text.trim() });
  };

  const { categories, programs, contactTypes } = catalogs;
  const talentOrContactOutOfScope =
    filters.scope !== "reviewed" && (filters.category_ids.length > 0 || filters.contact_type_ids.length > 0);
  const byGuest = filters.view !== "videos";
  const notSeenOutOfScope = filters.scope !== "reviewed" && byGuest && filters.not_seen_months !== "";
  const missingOutOfScope = filters.scope !== "reviewed" && byGuest && filters.missing.length > 0;

  return (
    <aside className={`search-filters${open ? " open" : ""}`} aria-label="Filtros de búsqueda">
      <div className="search-filters-head">
        <h2>Filtros</h2>
        <button type="button" className="only-mobile" onClick={onClose}>
          Cerrar
        </button>
      </div>

      <form className="filter-text" onSubmit={submitText} role="search">
        <label>
          Texto libre
          <input
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Invitado, título, descripción o #hashtag"
          />
        </label>
        <button type="submit">Buscar</button>
      </form>

      <CheckList
        legend="Tipo de talento"
        items={categories.items}
        loading={categories.loading}
        error={categories.error}
        selected={filters.category_ids}
        onChange={(ids) => onChange({ category_ids: ids })}
      />

      <CheckList
        legend="Programa"
        items={programs.items}
        loading={programs.loading}
        error={programs.error}
        selected={filters.program_ids}
        onChange={(ids) => onChange({ program_ids: ids })}
      />

      <fieldset className="filter-group">
        <legend>Contacto</legend>
        <label>
          ¿Tiene contacto?
          <select value={filters.has_contacts} onChange={(e) => onChange({ has_contacts: e.target.value })}>
            <option value="">Cualquiera</option>
            <option value="true">Con contacto</option>
            <option value="false">Sin contacto</option>
          </select>
        </label>
      </fieldset>

      <CheckList
        legend="Tipo de contacto"
        items={contactTypes.items}
        loading={contactTypes.loading}
        error={contactTypes.error}
        selected={filters.contact_type_ids}
        onChange={(ids) => onChange({ contact_type_ids: ids })}
      />

      <fieldset className="filter-group">
        <legend>Fecha de publicación</legend>
        <label>
          Desde
          <input
            type="date"
            value={filters.published_from}
            onChange={(e) => onChange({ published_from: e.target.value })}
          />
        </label>
        <label>
          Hasta
          <input
            type="date"
            value={filters.published_to}
            onChange={(e) => onChange({ published_to: e.target.value })}
          />
        </label>
      </fieldset>

      {byGuest && (
        <fieldset className="filter-group">
          <legend>Seguimiento</legend>
          <label>
            Sin salir hace
            <select
              value={filters.not_seen_months}
              onChange={(e) => onChange({ not_seen_months: e.target.value })}
            >
              <option value="">Cualquiera</option>
              {NOT_SEEN_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </fieldset>
      )}

      {byGuest && (
        <CheckList
          legend="Datos que faltan"
          items={MISSING_OPTIONS}
          loading={false}
          error=""
          selected={filters.missing}
          onChange={(values) => onChange({ missing: values })}
        />
      )}

      {missingOutOfScope && (
        <p className="muted filter-note" role="note">
          «Datos que faltan» solo aplica a invitados registrados: los sin revisar no tienen ficha y quedan
          fuera mientras esté activo.
        </p>
      )}

      {notSeenOutOfScope && (
        <p className="muted filter-note" role="note">
          «Sin salir hace» solo cuenta a invitados registrados con participaciones revisadas: los sin
          revisar quedan fuera mientras esté activo.
        </p>
      )}

      {talentOrContactOutOfScope && (
        <p className="muted filter-note" role="note">
          El tipo de talento y el tipo de contacto solo aplican a invitados revisados: los sin revisar
          quedan fuera mientras estén activos.
        </p>
      )}

      <div className="filter-actions">
        <button type="button" onClick={onClear}>
          Limpiar filtros
        </button>
        <button type="button" className="primary only-mobile" onClick={onClose}>
          Ver resultados
        </button>
      </div>
    </aside>
  );
}
