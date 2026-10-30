import { useState } from "react";

// Barra para asignar (o quitar) una categoría a los invitados marcados en los resultados.
// Con nada marcado solo ofrece "Seleccionar la página"; con marcados muestra la categoría y las acciones.
export default function BulkBar({
  selectedCount,
  selectableCount,
  allSelected,
  categories,
  busy,
  message,
  error,
  onToggleAll,
  onClear,
  onApply,
}) {
  const [categoryId, setCategoryId] = useState("");
  if (selectableCount === 0) return null;

  const noCategory = categoryId === "";
  return (
    <div className={`bulk-bar${selectedCount > 0 ? " active" : ""}`} role="region" aria-label="Categoría de los seleccionados">
      <div className="bulk-row">
        <button type="button" onClick={onToggleAll} disabled={busy}>
          {allSelected ? "Quitar la selección de la página" : "Seleccionar la página"}
        </button>
        {selectedCount > 0 && (
          <>
            <span className="bulk-count">
              {selectedCount === 1 ? "1 seleccionado" : `${selectedCount} seleccionados`}
            </span>
            <label className="bulk-category">
              Categoría
              <select value={categoryId} onChange={(e) => setCategoryId(e.target.value)} disabled={busy}>
                <option value="">Elige una categoría</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="primary" disabled={busy || noCategory} onClick={() => onApply(categoryId, "add")}>
              Agregar
            </button>
            <button type="button" disabled={busy || noCategory} onClick={() => onApply(categoryId, "remove")}>
              Quitar
            </button>
            <button type="button" onClick={onClear} disabled={busy}>
              Cancelar
            </button>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="bulk-message">
          {message}
        </p>
      )}
    </div>
  );
}
