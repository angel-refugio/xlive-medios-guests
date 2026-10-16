import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { createFakeBackend, callsTo } from "../../test/fakeBackend.js";
import { fakeResponse } from "../../test/helpers.js";
import { renderApp } from "../../test/renderApp.jsx";
import { activeFilterCount, readFilters, withChanges } from "./filters.js";

const participation = (n, overrides = {}) => ({
  video_id: n,
  youtube_video_id: `yt${n}`,
  title: `Video ${n}`,
  published_at: "2024-05-05T12:00:00+00:00",
  program: null,
  video_type: null,
  event_borough: null,
  reviewed: true,
  ...overrides,
});

const ana = {
  id: 1,
  full_name: "Ana López",
  status: "reviewed",
  categories: [{ id: 2, name: "Cantante" }],
  approx_age: 34,
  borough: { id: 1, name: "Coyoacán" },
  contact_count: 2,
  contact_types: ["Celular", "Instagram"],
  participations: [participation(1, { program: "Buenos días", video_type: "Entrevista" })],
};
const luis = {
  ...ana,
  id: 2,
  full_name: "Luis Pérez",
  categories: [],
  approx_age: null,
  borough: null,
  contact_count: 0,
  contact_types: [],
  participations: [],
};
const carlos = {
  id: null,
  full_name: "Carlos Díaz",
  status: "unreviewed",
  categories: [],
  approx_age: null,
  borough: null,
  contact_count: 0,
  contact_types: [],
  participations: [participation(7, { title: "Pendiente de revisar", reviewed: false })],
};

const lastSearch = (fetchMock) => {
  const calls = callsTo(fetchMock, "GET", "/search/guests");
  return new URLSearchParams(calls[calls.length - 1][0].split("?")[1] || "");
};

describe("Buscador", () => {
  it("aparece en la navegación y muestra los invitados con sus datos", async () => {
    createFakeBackend({ searchGuests: [ana, luis], pageSize: 20 });
    renderApp("/search");
    expect(await screen.findByRole("link", { name: "Buscar" })).toHaveAttribute("href", "/search");

    const card = (await screen.findByRole("link", { name: "Ana López" })).closest("article");
    expect(card).toHaveTextContent("Revisado");
    expect(card).toHaveTextContent("Cantante");
    expect(card).toHaveTextContent("34");
    expect(card).toHaveTextContent("Coyoacán");
    expect(card).toHaveTextContent("Buenos días · Entrevista");
    expect(within(card).getByRole("link", { name: "Ver en YouTube" })).toHaveAttribute(
      "href",
      "https://www.youtube.com/watch?v=yt1"
    );
    expect(screen.getByRole("link", { name: "Ana López" })).toHaveAttribute("href", "/guests/1");
    expect(screen.getByText("2 invitados")).toBeInTheDocument();
  });

  it("los contactos solo muestran su tipo, ocultos por seguridad, o que no hay contacto", async () => {
    createFakeBackend({ searchGuests: [ana, luis], pageSize: 20 });
    renderApp("/search");
    expect(await screen.findByText("Contactos: Celular, Instagram (ocultos por seguridad)")).toBeInTheDocument();
    expect(screen.getByText("El invitado no tiene contacto")).toBeInTheDocument();
    expect(screen.getByText("Sin participaciones registradas.")).toBeInTheDocument();
  });

  it("valores vacíos se muestran como 'sin dato'", async () => {
    createFakeBackend({ searchGuests: [luis], pageSize: 20 });
    renderApp("/search");
    const card = (await screen.findByRole("link", { name: "Luis Pérez" })).closest("article");
    expect(card.textContent.match(/sin dato/g)).toHaveLength(3);
  });

  it("por defecto busca solo revisados y los botones de alcance cambian la búsqueda", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await screen.findByRole("link", { name: "Ana López" });
    expect(screen.getByRole("button", { name: "Revisados" })).toHaveAttribute("aria-pressed", "true");
    expect(lastSearch(fetchMock).get("scope")).toBe("reviewed");

    await user.click(screen.getByRole("button", { name: "Ambos" }));
    await waitFor(() => expect(lastSearch(fetchMock).get("scope")).toBe("both"));
    expect(screen.getByRole("button", { name: "Ambos" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/propuestas de la IA/)).toBeInTheDocument();
  });

  it("un invitado sin revisar no tiene ficha, lleva etiqueta y marca sus participaciones", async () => {
    createFakeBackend({ searchGuests: [carlos], pageSize: 20 });
    renderApp("/search?scope=unreviewed");
    const card = (await screen.findByRole("heading", { name: "Carlos Díaz" })).closest("article");
    expect(within(card).queryByRole("link", { name: "Carlos Díaz" })).not.toBeInTheDocument();
    expect(card).toHaveClass("unreviewed");
    expect(card).toHaveTextContent("Contactos: se registran al revisar");
    expect(card.querySelectorAll(".badge-unreviewed")).toHaveLength(2); // el invitado y su participación
  });

  it("filtros: talento, programa, contacto, tipo de contacto y fechas se envían a la API", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await screen.findByRole("link", { name: "Ana López" });

    await user.click(await screen.findByRole("checkbox", { name: "Cantante" }));
    await user.click(screen.getByRole("checkbox", { name: "Actor" }));
    await user.click(screen.getByRole("checkbox", { name: "Buenos días" }));
    await user.selectOptions(screen.getByLabelText("¿Tiene contacto?"), "true");
    await user.click(screen.getByRole("checkbox", { name: "Celular" }));
    await user.type(screen.getByLabelText("Desde"), "2024-01-01");
    await user.type(screen.getByLabelText("Hasta"), "2024-12-31");

    await waitFor(() => {
      const q = lastSearch(fetchMock);
      expect(q.getAll("category_ids")).toEqual(["2", "1"]);
      expect(q.getAll("program_ids")).toEqual(["1"]);
      expect(q.get("has_contacts")).toBe("true");
      expect(q.getAll("contact_type_ids")).toEqual(["1"]);
      expect(q.get("published_from")).toBe("2024-01-01");
      expect(q.get("published_to")).toBe("2024-12-31");
    });
  });

  it("el texto se busca con Enter o con el botón, no en cada tecla", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await screen.findByRole("link", { name: "Ana López" });
    const before = callsTo(fetchMock, "GET", "/search/guests").length;

    await user.type(screen.getByLabelText(/Nombre del invitado/), "lopez");
    expect(callsTo(fetchMock, "GET", "/search/guests")).toHaveLength(before);

    await user.type(screen.getByLabelText(/Nombre del invitado/), "{Enter}");
    await waitFor(() => expect(lastSearch(fetchMock).get("q")).toBe("lopez"));
  });

  it("los filtros vienen de la URL y 'Limpiar filtros' los quita conservando el alcance", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search?scope=both&q=ana&category_ids=2&has_contacts=false");
    await screen.findByRole("link", { name: "Ana López" });
    expect(screen.getByLabelText(/Nombre del invitado/)).toHaveValue("ana");
    expect(screen.getByRole("checkbox", { name: "Cantante" })).toBeChecked();
    expect(screen.getByLabelText("¿Tiene contacto?")).toHaveValue("false");
    expect(screen.getByRole("button", { name: "Filtros (3)" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Limpiar filtros" }));
    await waitFor(() => {
      const q = lastSearch(fetchMock);
      expect(q.get("scope")).toBe("both");
      expect(q.get("q")).toBeNull();
      expect(q.getAll("category_ids")).toEqual([]);
    });
    expect(screen.getByLabelText(/Nombre del invitado/)).toHaveValue("");
    expect(screen.getByRole("checkbox", { name: "Cantante" })).not.toBeChecked();
  });

  it("avisa que talento y tipo de contacto solo aplican a revisados cuando hay sin revisar", async () => {
    createFakeBackend({ searchGuests: [carlos], pageSize: 20 });
    renderApp("/search?scope=both&category_ids=2");
    expect(await screen.findByRole("note")).toHaveTextContent("solo aplican a invitados revisados");
  });

  it("sin resultados explica si hay filtros activos", async () => {
    createFakeBackend({ searchGuests: [] });
    const { unmount } = renderApp("/search");
    expect(await screen.findByText("Todavía no hay invitados en este alcance.")).toBeInTheDocument();
    unmount();

    createFakeBackend({ searchGuests: [] });
    renderApp("/search?q=nadie");
    expect(await screen.findByText(/Ningún invitado cumple estos filtros/)).toBeInTheDocument();
  });

  it("pagina: Siguiente pide la página 2 y conserva los filtros", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana, luis, carlos], pageSize: 2 });
    const user = userEvent.setup();
    renderApp("/search?scope=both");
    expect(await screen.findByText("Página 1 de 2 · 3 invitados")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Siguiente" }));
    expect(await screen.findByRole("heading", { name: "Carlos Díaz" })).toBeInTheDocument();
    const q = lastSearch(fetchMock);
    expect(q.get("page")).toBe("2");
    expect(q.get("scope")).toBe("both");
  });

  it("muestra solo 3 participaciones y 'Mostrar más' despliega el resto", async () => {
    const many = { ...ana, participations: [1, 2, 3, 4, 5].map((n) => participation(n)) };
    createFakeBackend({ searchGuests: [many], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    expect(await screen.findByText("Participaciones (5)")).toBeInTheDocument();
    expect(screen.queryByText("Video 4")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Mostrar 2 más" }));
    expect(screen.getByText("Video 5")).toBeInTheDocument();
  });

  it("en celular el botón Filtros abre el panel y 'Cerrar' lo cierra", async () => {
    createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await screen.findByRole("link", { name: "Ana López" });
    const toggle = screen.getByRole("button", { name: "Filtros" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    const panel = screen.getByRole("complementary", { name: "Filtros de búsqueda" });
    expect(panel).not.toHaveClass("open");

    await user.click(toggle);
    expect(panel).toHaveClass("open");
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    await user.click(screen.getByRole("button", { name: "Ver resultados" }));
    expect(panel).not.toHaveClass("open");
  });

  it("un error de la API se muestra como alerta", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    createFakeBackend({
      onRequest: (url) =>
        url.includes("/search/guests") ? fakeResponse(422, { detail: "El rango de fechas está al revés" }) : undefined,
    });
    renderApp("/search");
    expect(await screen.findByRole("alert")).toHaveTextContent("El rango de fechas está al revés");
  });
});

describe("filtros de la URL", () => {
  it("ignora lo que no entiende y usa revisados por defecto", () => {
    const f = readFilters(new URLSearchParams("scope=todos&category_ids=abc&category_ids=3&has_contacts=quizas&page=-4"));
    expect(f.scope).toBe("reviewed");
    expect(f.category_ids).toEqual([3]);
    expect(f.has_contacts).toBe("");
    expect(f.page).toBe(1);
  });

  it("withChanges vuelve a la página 1, no guarda valores por defecto y reemplaza listas", () => {
    const base = new URLSearchParams("scope=both&page=4&category_ids=1&category_ids=2");
    const next = withChanges(base, { category_ids: [5], q: "" });
    expect(next.toString()).toBe("scope=both&category_ids=5");
    expect(withChanges(base, { scope: "reviewed" }).toString()).toBe("category_ids=1&category_ids=2");
    expect(withChanges(base, { page: 3 }).get("page")).toBe("3");
  });

  it("cuenta los filtros activos sin contar el alcance", () => {
    expect(activeFilterCount(readFilters(new URLSearchParams("scope=both")))).toBe(0);
    expect(activeFilterCount(readFilters(new URLSearchParams("q=a&program_ids=1&program_ids=2")))).toBe(2);
  });
});
