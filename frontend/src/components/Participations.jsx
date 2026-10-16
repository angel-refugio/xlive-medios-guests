import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client.js";
import { useRemoteOptions } from "../hooks/useRemoteOptions.js";

const videoOption = (v) => ({ id: v.id, label: v.title });
const guestOption = (g) => ({ id: g.id, label: g.full_name });

// Participaciones (invitado ↔ video). Se usa desde dos lados:
//  - mode="guest": en el detalle de un invitado (a qué videos fue) → se elige un video para agregar.
//  - mode="video": en el detalle de un video (qué invitados salieron) → se elige un invitado para agregar.
export default function Participations({ mode, id }) {
  const isGuestMode = mode === "guest";
  const listPath = isGuestMode ? `/guests/${id}/participations` : `/videos/${id}/participations`;
  const noun = isGuestMode ? "video" : "invitado";

  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [selected, setSelected] = useState("");
  const [notes, setNotes] = useState("");
  const [formError, setFormError] = useState("");
  const [rowError, setRowError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editNotes, setEditNotes] = useState("");

  // Lo que se muestra de cada fila según el lado desde el que se mira.
  const target = (p) =>
    isGuestMode
      ? { key: p.video.id, label: p.video.title, to: `/videos/${p.video.id}` }
      : { key: p.guest.id, label: p.guest.full_name, to: `/guests/${p.guest.id}` };
  const itemPath = (p) => `/guests/${p.guest.id}/participations/${p.id}`;

  const load = useCallback(async () => {
    try {
      setItems(await api.get(listPath));
      setLoadError("");
    } catch (err) {
      console.error("[components.Participations.load] No se pudieron cargar las participaciones:", err);
      setLoadError(err.message);
    } finally {
      setLoading(false);
    }
  }, [listPath]);

  useEffect(() => {
    load();
  }, [load]);

  // Opciones para agregar: las primeras 200; al escribir se buscan por texto en el servidor.
  const options = useRemoteOptions(
    isGuestMode ? "/videos" : "/guests",
    isGuestMode ? videoOption : guestOption,
    selected
  );

  const linked = new Set(items.map((p) => target(p).key));
  const available = options.options.filter((o) => !linked.has(o.id));

  async function onAdd(event) {
    event.preventDefault();
    setFormError("");
    if (!selected) {
      setFormError(`Elige un ${noun}`);
      return;
    }
    const body = {
      video_id: isGuestMode ? Number(selected) : id,
      notes: notes.trim() === "" ? null : notes.trim(),
    };
    setBusy(true);
    try {
      await api.post(`/guests/${isGuestMode ? id : selected}/participations`, body);
      setSelected("");
      setNotes("");
      await load();
    } catch (err) {
      setFormError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function onSaveNotes(p) {
    setRowError("");
    setBusy(true);
    try {
      await api.patch(itemPath(p), { notes: editNotes.trim() === "" ? null : editNotes.trim() });
      setEditingId(null);
      await load();
    } catch (err) {
      setRowError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function onRemove(p) {
    setRowError("");
    const ok = window.confirm(
      `¿Quitar a ${p.guest.full_name} del video "${p.video.title}"? No se borra el invitado ni el video. Esta acción no se puede deshacer.`
    );
    if (!ok) return;
    setBusy(true);
    try {
      await api.del(itemPath(p));
      await load();
    } catch (err) {
      setRowError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card-wide contacts">
      <h2>Participaciones</h2>
      <p className="muted">
        {isGuestMode ? "Videos en los que aparece este invitado." : "Invitados que aparecen en este video."}
      </p>
      {loading && <p className="muted">Cargando…</p>}
      {loadError && (
        <p role="alert" className="error">
          {loadError}
        </p>
      )}
      {rowError && (
        <p role="alert" className="error">
          {rowError}
        </p>
      )}
      {!loading && !loadError && items.length === 0 && (
        <p className="muted">
          {isGuestMode ? "Este invitado aún no tiene participaciones." : "Este video aún no tiene invitados vinculados."}
        </p>
      )}

      <ul className="item-list">
        {items.map((p) => {
          const t = target(p);
          return (
            <li key={p.id} className="contact-row">
              {editingId === p.id ? (
                <form
                  aria-label="Editar notas"
                  className="inline-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    onSaveNotes(p);
                  }}
                >
                  <label>
                    Notas de {t.label}
                    <input value={editNotes} onChange={(e) => setEditNotes(e.target.value)} autoFocus />
                  </label>
                  <button type="submit" disabled={busy}>
                    Guardar
                  </button>
                  <button type="button" onClick={() => setEditingId(null)}>
                    Cancelar
                  </button>
                </form>
              ) : (
                <>
                  <span className="item-name">
                    <Link to={t.to}>{t.label}</Link>
                    {p.notes && <span className="muted"> — {p.notes}</span>}
                  </span>
                  <span className="item-actions">
                    <button
                      type="button"
                      aria-label={`Editar notas de ${t.label}`}
                      disabled={busy}
                      onClick={() => {
                        setRowError("");
                        setEditingId(p.id);
                        setEditNotes(p.notes ?? "");
                      }}
                    >
                      Editar notas
                    </button>
                    <button
                      type="button"
                      className="danger"
                      aria-label={`Quitar ${t.label}`}
                      disabled={busy}
                      onClick={() => onRemove(p)}
                    >
                      Quitar
                    </button>
                  </span>
                </>
              )}
            </li>
          );
        })}
      </ul>

      <h3>Agregar {isGuestMode ? "a un video" : "un invitado"}</h3>
      <form aria-label="Nueva participación" onSubmit={onAdd} className="form-grid">
        <label>
          {`Buscar ${noun}`}
          <input
            type="search"
            value={options.query}
            onChange={(e) => options.setQuery(e.target.value)}
            placeholder={isGuestMode ? "Título o ID de YouTube" : "Nombre del invitado"}
          />
        </label>
        <label>
          {isGuestMode ? "Video" : "Invitado"}
          <select value={selected} onChange={(e) => setSelected(e.target.value)}>
            <option value="">— Elige un {noun} —</option>
            {available.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {options.total > options.shown && (
          <p className="muted">
            Se muestran {options.shown} de {options.total}; escribe en «Buscar {noun}» para acotar.
          </p>
        )}
        {options.query.trim() && !options.loading && options.shown === 0 && (
          <p className="muted">Ningún {noun} coincide con la búsqueda.</p>
        )}
        <label>
          Notas
          <input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
        {formError && (
          <p role="alert" className="error">
            {formError}
          </p>
        )}
        <div className="form-actions">
          <button type="submit" disabled={busy}>
            Agregar participación
          </button>
        </div>
      </form>
    </div>
  );
}
