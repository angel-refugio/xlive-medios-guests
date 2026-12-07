import { useEffect, useState } from "react";
import { api } from "../../api/client.js";
import Pager from "../../components/Pager.jsx";
import VideoResultCard from "./VideoResultCard.jsx";

// Vista "Por conductor": videos donde aparece un conductor, con su programa e invitados.
export default function HostSearch({ filters, onChange, programs }) {
  const [hosts, setHosts] = useState(null);
  const [hostsError, setHostsError] = useState("");
  const [state, setState] = useState({ data: null, error: "" });
  const { host_id: hostId, scope, program_ids: programIds, published_from: from, published_to: to, page } = filters;
  const programKey = programIds.join(",");

  useEffect(() => {
    let cancelled = false;
    api
      .get("/search/hosts")
      .then((list) => !cancelled && setHosts(list))
      .catch((err) => {
        console.error("[pages.HostSearch.loadHosts] No se pudieron cargar los conductores:", err);
        if (!cancelled) setHostsError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    setState({ data: null, error: "" });
    if (!hostId) return undefined;
    let cancelled = false;
    api
      .get("/search/by-host", {
        host_id: hostId,
        scope,
        program_ids: programKey ? programKey.split(",") : [],
        published_from: from,
        published_to: to,
        page,
      })
      .then((data) => !cancelled && setState({ data, error: "" }))
      .catch((err) => {
        console.error("[pages.HostSearch.search] No se pudo buscar por conductor:", err);
        if (!cancelled) setState({ data: null, error: err.message });
      });
    return () => {
      cancelled = true;
    };
  }, [hostId, scope, programKey, from, to, page]);

  const { data, error } = state;
  return (
    <div>
      <div className="inline-form">
        <label>
          Conductor
          <select value={hostId} onChange={(e) => onChange({ host_id: e.target.value })}>
            <option value="">— Elige un conductor —</option>
            {(hosts ?? []).map((h) => (
              <option key={h.id} value={h.id}>
                {h.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Programa
          <select value={programIds[0] ?? ""} onChange={(e) => onChange({ program_ids: e.target.value })}>
            <option value="">Cualquiera</option>
            {programs.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Desde
          <input type="date" value={from} onChange={(e) => onChange({ published_from: e.target.value })} />
        </label>
        <label>
          Hasta
          <input type="date" value={to} onChange={(e) => onChange({ published_to: e.target.value })} />
        </label>
      </div>
      <p className="muted scope-note">La lista incluye a los conductores de videos ya revisados.</p>
      {scope !== "reviewed" && programIds.length > 0 && (
        <p className="muted" role="note">
          Los videos sin revisar todavía no tienen programa asignado y quedan fuera al filtrar por programa.
        </p>
      )}

      <div className="search-results" aria-live="polite">
        {(hostsError || error) && (
          <p role="alert" className="error">
            {hostsError || error}
          </p>
        )}
        {hostId && !data && !error && <p className="muted">Cargando…</p>}
        {data && data.total === 0 && <p className="muted">No hay videos de este conductor en este alcance.</p>}
        {data && data.total > 0 && (
          <>
            <p className="muted">{`${data.total} ${data.total === 1 ? "video" : "videos"}`}</p>
            <div className="result-list">
              {data.items.map((video) => (
                <div key={video.id}>
                  {!video.host_reviewed && (
                    <span className="badge badge-unreviewed">Video no revisado · conductor propuesto</span>
                  )}
                  <VideoResultCard video={video} />
                </div>
              ))}
            </div>
            <Pager page={page} pageSize={data.page_size} total={data.total} noun="videos" onPage={(n) => onChange({ page: n })} />
          </>
        )}
      </div>
    </div>
  );
}
