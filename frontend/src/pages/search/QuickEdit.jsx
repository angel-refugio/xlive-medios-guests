import { useState } from "react";
import { api } from "../../api/client.js";

// Edición rápida de la edad aproximada y la alcaldía desde la tarjeta del invitado (sin abrir su ficha).
// Dejar un campo vacío borra el dato; la categoría se asigna en lote desde la barra de selección.
export default function QuickEdit({ guest, boroughs, onSaved }) {
  const [open, setOpen] = useState(false);
  const [age, setAge] = useState("");
  const [borough, setBorough] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const start = () => {
    setAge(guest.approx_age ?? "");
    setBorough(guest.borough ? String(guest.borough.id) : "");
    setError("");
    setOpen(true);
  };

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await api.patch(`/guests/${guest.id}`, {
        approx_age: age === "" ? null : Number(age),
        borough_id: borough === "" ? null : Number(borough),
      });
      setOpen(false);
      onSaved();
    } catch (err) {
      console.error("[pages.search.QuickEdit.save] No se pudo guardar el invitado:", err);
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  if (!open) {
    return (
      <button type="button" className="quick" onClick={start} aria-label={`Editar edad y alcaldía de ${guest.full_name}`}>
        Editar edad y alcaldía
      </button>
    );
  }

  return (
    <form className="quick-edit" onSubmit={save} aria-label={`Edad y alcaldía de ${guest.full_name}`}>
      <label>
        Edad aproximada
        <input type="number" min="0" max="120" value={age} onChange={(e) => setAge(e.target.value)} />
      </label>
      <label>
        Alcaldía
        <select value={borough} onChange={(e) => setBorough(e.target.value)}>
          <option value="">Sin dato</option>
          {boroughs.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="quick-edit-actions">
        <button type="submit" disabled={saving}>
          {saving ? "Guardando…" : "Guardar"}
        </button>
        <button type="button" onClick={() => setOpen(false)} disabled={saving}>
          Cancelar
        </button>
      </div>
    </form>
  );
}
