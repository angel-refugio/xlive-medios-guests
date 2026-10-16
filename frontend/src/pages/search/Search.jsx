import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client.js";
import Pager from "../../components/Pager.jsx";
import { useCatalog } from "../../hooks/useCatalog.js";
import GuestResultCard from "./GuestResultCard.jsx";
import SearchFilters from "./SearchFilters.jsx";
import { SCOPES, activeFilterCount, readFilters, withChanges } from "./filters.js";

// Buscador de invitados (Fase 4). Los filtros viven en la URL; el panel de filtros queda fijo en
// pantallas grandes y se abre como panel en el celular.
export default function Search() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => readFilters(params), [params]);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [state, setState] = useState({ data: null, error: "" });

  const catalogs = {
    categories: useCatalog("guest-categories"),
    programs: useCatalog("programs"),
    contactTypes: useCatalog("contact-types"),
  };

  const query = params.toString();
  useEffect(() => {
    let cancelled = false;
    setState({ data: null, error: "" });
    api
      .get("/search/guests", readFilters(new URLSearchParams(query)))
      .then((data) => {
        if (!cancelled) setState({ data, error: "" });
      })
      .catch((err) => {
        console.error("[pages.Search.load] No se pudo buscar invitados:", err);
        if (!cancelled) setState({ data: null, error: err.message });
      });
    return () => {
      cancelled = true;
    };
  }, [query]);

  const change = (changes) => setParams(withChanges(params, changes));
  const clear = () => setParams(withChanges(new URLSearchParams(), { scope: filters.scope }));
  const { data, error } = state;
  const activeCount = activeFilterCount(filters);

  return (
    <section className="search-page">
      <div className="page-head">
        <h1>Buscar</h1>
        <button
          type="button"
          className="search-filters-toggle only-mobile"
          aria-expanded={filtersOpen}
          onClick={() => setFiltersOpen(true)}
        >
          {activeCount > 0 ? `Filtros (${activeCount})` : "Filtros"}
        </button>
      </div>

      <div className="scope-buttons" role="group" aria-label="Alcance de la búsqueda">
        {SCOPES.map((scope) => (
          <button
            key={scope.value}
            type="button"
            aria-pressed={filters.scope === scope.value}
            onClick={() => change({ scope: scope.value })}
          >
            {scope.label}
          </button>
        ))}
      </div>
      {filters.scope !== "reviewed" && (
        <p className="muted scope-note">
          Los invitados sin revisar son propuestas de la IA que todavía no confirma una persona.
        </p>
      )}

      <div className="search-layout">
        <SearchFilters
          filters={filters}
          onChange={change}
          onClear={clear}
          catalogs={catalogs}
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
        />

        <div className="search-results" aria-live="polite">
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          {!data && !error && <p className="muted">Cargando…</p>}

          {data && data.total === 0 && (
            <p className="muted">
              {activeCount > 0
                ? "Ningún invitado cumple estos filtros. Prueba quitar alguno."
                : "Todavía no hay invitados en este alcance."}
            </p>
          )}
          {data && data.total > 0 && data.items.length === 0 && (
            <p className="muted">
              Esta página no tiene resultados. <button onClick={() => change({ page: 1 })}>Ir a la primera página</button>
            </p>
          )}

          {data && data.items.length > 0 && (
            <>
              <p className="muted">{`${data.total} ${data.total === 1 ? "invitado" : "invitados"}`}</p>
              <div className="result-list">
                {data.items.map((guest) => (
                  <GuestResultCard key={guest.id ?? `candidate-${guest.full_name}`} guest={guest} />
                ))}
              </div>
            </>
          )}

          {data && data.total > 0 && (
            <Pager
              page={filters.page}
              pageSize={data.page_size}
              total={data.total}
              noun="invitados"
              onPage={(n) => change({ page: n })}
            />
          )}
        </div>
      </div>
    </section>
  );
}
