import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client.js";

const FORMATS = [
  { value: "csv", label: "CSV", hint: "tabla para abrir en Excel u otras hojas de cálculo" },
  { value: "pdf", label: "PDF", hint: "tabla lista para imprimir o compartir" },
];

// Guarda el archivo recibido con el nombre que indica el servidor.
function saveFile({ blob, filename }) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

// Ventana para exportar lo que muestra Buscar: el admin elige CSV o PDF y escribe su contraseña, que
// se pide en CADA exportación y la valida el servidor.
export default function ExportDialog({ view, filters, onClose }) {
  const [format, setFormat] = useState("csv");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const passwordRef = useRef(null);

  useEffect(() => {
    passwordRef.current?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function submit(event) {
    event.preventDefault();
    setError("");
    if (!password) {
      setError("Escribe tu contraseña para exportar");
      return;
    }
    setBusy(true);
    try {
      saveFile(await api.download("/export/search", { view, format, password, filters }));
      onClose();
    } catch (err) {
      console.error("[pages.search.ExportDialog.submit] No se pudo exportar:", err);
      setError(err.message);
      setPassword("");
      setBusy(false);
      passwordRef.current?.focus();
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form
        className="modal card-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-title"
        onSubmit={submit}
      >
        <h2 id="export-title">Exportar resultados</h2>
        <p className="muted">
          {view === "guests"
            ? "Se exportan los invitados de la búsqueda actual, con sus filtros. El archivo incluye datos de contacto: compártelo con cuidado."
            : "Se exportan los videos de la búsqueda actual, con sus filtros."}
        </p>

        <fieldset className="filter-group">
          <legend>Formato</legend>
          {FORMATS.map((item) => (
            <label key={item.value} className="check">
              <input
                type="radio"
                name="export-format"
                value={item.value}
                checked={format === item.value}
                onChange={() => setFormat(item.value)}
              />
              <span>
                <strong>{item.label}</strong> <span className="muted">— {item.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>

        <label>
          Contraseña del administrador
          <input
            ref={passwordRef}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>

        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div className="form-actions">
          <button type="submit" disabled={busy}>
            {busy ? "Exportando…" : "Exportar"}
          </button>
          <button type="button" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
        </div>
      </form>
    </div>
  );
}
