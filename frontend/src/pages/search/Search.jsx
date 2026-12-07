import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client.js";
import Pager from "../../components/Pager.jsx";
import { useCatalog } from "../../hooks/useCatalog.js";
import BulkBar from "./BulkBar.jsx";
import GuestResultCard from "./GuestResultCard.jsx";
import VideoResultCard from "./VideoResultCard.jsx";
import SearchFilters from "./SearchFilters.jsx";
import HostSearch from "./HostSearch.jsx";
import ExportDialog from "./ExportDialog.jsx";
import { SCOPES, VIEWS, activeFilterCount, readFilters, toExportFilters, withChanges } from "./filters.js";

// Buscador de invitados (Fase 4). Los filtros viven en la URL; el panel de filtros queda fijo en
// pantallas grandes y se abre como panel en el celular.
export default function Search() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => readFilters(params), [params]);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  // `view` dice de qué vista son los datos: al cambiar de vista no se pintan con la tarjeta equivocada.
  const [state, setState] = useState({ data: null, error: "", view: "guests" });
  // Invitados marcados para asignarles una categoría en lote (solo los de la página actual).
  const [selected, setSelected] = useState(() => new Set());
  const [bulk, setBulk] = useState({ busy: false, message: "", error: "" });
  const [reload, setReload] = useState(0);

  const catalogs = {
    categories: useCatalog("guest-categories"),
    programs: useCatalog("programs"),
    contactTypes: useCatalog("contact-types"),
    boroughs: useCatalog("boroughs"),
  };

  const query = params.toString();
  useEffect(() => {
    let cancelled = false;
    const { view, host_id: _hostId, ...allFilters } = readFilters(new URLSearchParams(query));
    if (view === "hosts") return undefined; // esa vista hace su propia consulta
    // "Sin salir hace" y "Datos que faltan" solo los entiende la búsqueda por invitado.
    const { not_seen_months: _notSeen, missing: _missing, ...videoFilters } = allFilters;
    const apiFilters = view === "guests" ? allFilters : videoFilters;
    setState({ data: null, error: "", view });
    api
      .get(VIEWS.find((v) => v.value === view).endpoint, apiFilters)
      .then((data) => {
        if (!cancelled) setState({ data, error: "", view });
      })
      .catch((err) => {
        console.error("[pages.Search.load] No se pudo hacer la búsqueda:", err);
        if (!cancelled) setState({ data: null, error: err.message, view });
      });
    return () => {
      cancelled = true;
    };
  }, [query, reload]);

  // Al cambiar de búsqueda o de página la selección y los avisos se limpian.
  useEffect(() => {
    setSelected(new Set());
    setBulk({ busy: false, message: "", error: "" });
  }, [query]);

  const change = (changes) => setParams(withChanges(params, changes));
  const clear = () => setParams(withChanges(new URLSearchParams(), { scope: filters.scope }));
  const current = state.view === filters.view;
  const data = current ? state.data : null;
  const error = current ? state.error : "";
  const activeCount = activeFilterCount(filters);
  const view = VIEWS.find((v) => v.value === filters.view);

  const selectableIds = data && filters.view === "guests" ? data.items.filter((g) => g.id !== null).map((g) => g.id) : [];
  const allSelected = selectableIds.length > 0 && selectableIds.every((id) => selected.has(id));
  const toggleGuest = (id) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(selectableIds));

  const applyCategory = async (categoryId, action) => {
    const category = catalogs.categories.items.find((c) => String(c.id) === String(categoryId));
    setBulk({ busy: true, message: "", error: "" });
    try {
      const result = await api.post("/guests/bulk/categories", {
        guest_ids: [...selected],
        category_id: Number(categoryId),
        action,
      });
      const plural = (n) => (n === 1 ? "1 invitado" : `${n} invitados`);
      const verb = action === "add" ? "agregada a" : "quitada a";
      const rest = [
        result.unchanged > 0 ? `${result.unchanged} ${action === "add" ? "ya la tenían" : "no la tenían"}` : "",
        result.not_found.length > 0 ? `${result.not_found.length} ya no existen` : "",
      ].filter(Boolean);
      setBulk({
        busy: false,
        error: "",
        message: `Categoría «${category?.name ?? categoryId}» ${verb} ${plural(result.changed)}${rest.length ? ` (${rest.join("; ")})` : ""}.`,
      });
      setSelected(new Set());
      setReload((n) => n + 1);
    } catch (err) {
      console.error("[pages.Search.applyCategory] No se pudo cambiar la categoría:", err);
      setBulk({ busy: false, message: "", error: err.message });
    }
  };

  return (
    <section className="search-page">
      <div className="page-head">
        <h1>Buscar</h1>
        <div className="page-actions">
          {(filters.view !== "hosts" || filters.host_id !== "") && (
            <button type="button" onClick={() => setExporting(true)}>
              Exportar
            </button>
          )}
          {filters.view !== "hosts" && (
              <button
                type="button"
                className="search-filters-toggle only-mobile"
                aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen(true)}
              >
                {activeCount > 0 ? `Filtros (${activeCount})` : "Filtros"}
              </button>
          )}
        </div>
      </div>
      {exporting && (
        <ExportDialog view={filters.view} filters={toExportFilters(filters)} onClose={() => setExporting(false)} />
      )}

      <div className="scope-buttons" role="group" aria-label="Vista de los resultados">
        {VIEWS.map((item) => (
          <button
            key={item.value}
            type="button"
            aria-pressed={filters.view === item.value}
            onClick={() => change({ view: item.value })}
          >
            {item.label}
          </button>
        ))}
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
      {filters.scope !== "reviewed" && filters.view !== "hosts" && (
        <p className="muted scope-note">
          Los invitados sin revisar son propuestas de la IA que todavía no confirma una persona.
        </p>
      )}

      {filters.view === "hosts" ? (
        <HostSearch filters={filters} onChange={change} programs={catalogs.programs.items} />
      ) : (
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
                ? `Ningún ${filters.view === "videos" ? "video" : "invitado"} cumple estos filtros. Prueba quitar alguno.`
                : `Todavía no hay ${view.noun} en este alcance.`}
            </p>
          )}
          {data && data.total > 0 && data.items.length === 0 && (
            <p className="muted">
              Esta página no tiene resultados. <button onClick={() => change({ page: 1 })}>Ir a la primera página</button>
            </p>
          )}

          {data && data.items.length > 0 && (
            <>
              <p className="muted">{`${data.total} ${data.total === 1 ? view.noun.slice(0, -1) : view.noun}`}</p>
              {filters.view === "guests" && (
                <BulkBar
                  selectedCount={selected.size}
                  selectableCount={selectableIds.length}
                  allSelected={allSelected}
                  categories={catalogs.categories.items}
                  busy={bulk.busy}
                  message={bulk.message}
                  error={bulk.error}
                  onToggleAll={toggleAll}
                  onClear={() => setSelected(new Set())}
                  onApply={applyCategory}
                />
              )}
              <div className="result-list">
                {filters.view === "videos"
                  ? data.items.map((video) => <VideoResultCard key={video.id} video={video} />)
                  : data.items.map((guest) => (
                      <GuestResultCard
                        key={guest.id ?? `candidate-${guest.full_name}`}
                        guest={guest}
                        selectable
                        selected={guest.id !== null && selected.has(guest.id)}
                        onToggle={toggleGuest}
                        boroughs={catalogs.boroughs.items}
                        onSaved={() => setReload((n) => n + 1)}
                      />
                    ))}
              </div>
            </>
          )}

          {data && data.total > 0 && (
            <Pager
              page={filters.page}
              pageSize={data.page_size}
              total={data.total}
              noun={view.noun}
              onPage={(n) => change({ page: n })}
            />
          )}
        </div>
      </div>
      )}
    </section>
  );
}
