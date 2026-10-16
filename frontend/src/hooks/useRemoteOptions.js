import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client.js";

const OPTIONS_LIMIT = 200;
const DEBOUNCE_MS = 300;

// Opciones de un selector con búsqueda por texto en el servidor (invitados, videos).
// Sin texto trae las primeras 200; al escribir (`setQuery`) pide solo las que coinciden.
// `selectedId` mantiene en la lista la opción elegida aunque deje de coincidir con la búsqueda.
export function useRemoteOptions(path, toOption, selectedId = "") {
  const [query, setQuery] = useState("");
  const [state, setState] = useState({ list: [], total: 0, loading: true, error: "" });
  const seen = useRef(new Map());
  const toOptionRef = useRef(toOption);
  toOptionRef.current = toOption;

  useEffect(() => {
    let cancelled = false;
    const text = query.trim();
    const timer = setTimeout(
      () => {
        api
          .get(path, { page_size: OPTIONS_LIMIT, q: text })
          .then((page) => {
            if (cancelled) return;
            const list = page.items.map(toOptionRef.current);
            list.forEach((o) => seen.current.set(String(o.id), o));
            setState({ list, total: page.total, loading: false, error: "" });
          })
          .catch((err) => {
            console.error(`[hooks.useRemoteOptions] No se pudo cargar ${path}:`, err);
            if (!cancelled) setState({ list: [], total: 0, loading: false, error: err.message });
          });
      },
      text ? DEBOUNCE_MS : 0
    );
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [path, query]);

  const options = useMemo(() => {
    const kept = selectedId ? seen.current.get(String(selectedId)) : null;
    if (kept && !state.list.some((o) => String(o.id) === String(selectedId))) return [kept, ...state.list];
    return state.list;
  }, [state.list, selectedId]);

  return { options, total: state.total, shown: state.list.length, loading: state.loading, error: state.error, query, setQuery };
}
