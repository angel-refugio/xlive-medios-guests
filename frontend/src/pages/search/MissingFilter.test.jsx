import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { createFakeBackend, callsTo } from "../../test/fakeBackend.js";
import { renderApp } from "../../test/renderApp.jsx";
import { activeFilterCount, readFilters, toExportFilters } from "./filters.js";

const ana = {
  id: 1, full_name: "Ana López", status: "reviewed", categories: [], approx_age: null, borough: null,
  contact_count: 0, contact_types: [], last_participation_at: null, months_since_last: null,
  recontact_level: null, participations: [],
};

const lastSearch = (fetchMock, path = "/search/guests") => {
  const calls = callsTo(fetchMock, "GET", path);
  return new URLSearchParams(calls[calls.length - 1][0].split("?")[1] || "");
};

const group = () => screen.getByRole("group", { name: "Datos que faltan" });

describe("filtro «Datos que faltan»", () => {
  it("ofrece los cuatro datos y se envía a la API al marcarlos", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await screen.findByRole("heading", { name: "Ana López" });
    expect(lastSearch(fetchMock).has("missing")).toBe(false);

    for (const name of ["Tipo de talento", "Edad", "Alcaldía", "Contacto"]) {
      expect(within(group()).getByRole("checkbox", { name })).not.toBeChecked();
    }

    await user.click(within(group()).getByRole("checkbox", { name: "Edad" }));
    await user.click(within(group()).getByRole("checkbox", { name: "Alcaldía" }));
    await waitFor(() => expect(lastSearch(fetchMock).getAll("missing")).toEqual(["age", "borough"]));

    await user.click(within(group()).getByRole("checkbox", { name: "Edad" }));
    await waitFor(() => expect(lastSearch(fetchMock).getAll("missing")).toEqual(["borough"]));
  });

  it("viene de la URL, ignora valores raros y cuenta como filtro activo", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    renderApp("/search?missing=age&missing=color&missing=age");
    await screen.findByRole("heading", { name: "Ana López" });
    expect(lastSearch(fetchMock).getAll("missing")).toEqual(["age"]);
    expect(within(group()).getByRole("checkbox", { name: "Edad" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Filtros (1)" })).toBeInTheDocument();
  });

  it("no aparece en la vista por video ni se manda a esa búsqueda", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], searchVideos: [], pageSize: 20 });
    renderApp("/search?view=videos&missing=age");
    await waitFor(() => expect(callsTo(fetchMock, "GET", "/search/videos").length).toBeGreaterThan(0));
    expect(screen.queryByRole("group", { name: "Datos que faltan" })).not.toBeInTheDocument();
    expect(lastSearch(fetchMock, "/search/videos").has("missing")).toBe(false);
  });

  it("avisa que los sin revisar quedan fuera cuando el alcance los incluye", async () => {
    createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    renderApp("/search?scope=both&missing=contact");
    expect(await screen.findByText(/«Datos que faltan» solo aplica a invitados registrados/)).toBeInTheDocument();
  });

  it("no avisa en el alcance de revisados", async () => {
    createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    renderApp("/search?missing=contact");
    await screen.findByRole("heading", { name: "Ana López" });
    expect(screen.queryByText(/«Datos que faltan» solo aplica/)).not.toBeInTheDocument();
  });

  it("«Limpiar filtros» desmarca los datos", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search?missing=age");
    await screen.findByRole("heading", { name: "Ana López" });
    await user.click(screen.getByRole("button", { name: "Limpiar filtros" }));
    await waitFor(() => expect(lastSearch(fetchMock).has("missing")).toBe(false));
  });
});

describe("filtros de la URL de «Datos que faltan»", () => {
  it("lee solo los valores válidos y sin repetir", () => {
    expect(readFilters(new URLSearchParams("missing=contact&missing=contact&missing=x")).missing).toEqual(["contact"]);
    expect(readFilters(new URLSearchParams("")).missing).toEqual([]);
  });

  it("cuenta en la vista por invitado y no en la de videos", () => {
    expect(activeFilterCount(readFilters(new URLSearchParams("missing=age&missing=contact")))).toBe(1);
    expect(activeFilterCount(readFilters(new URLSearchParams("view=videos&missing=age")))).toBe(0);
  });

  it("se exporta solo cuando hay datos elegidos", () => {
    const base = { scope: "reviewed", q: "", category_ids: [], program_ids: [], has_contacts: "", contact_type_ids: [] };
    expect(toExportFilters({ ...base, missing: ["age", "borough"] }).missing).toEqual(["age", "borough"]);
    expect(toExportFilters({ ...base, missing: [] })).not.toHaveProperty("missing");
    expect(toExportFilters(base)).not.toHaveProperty("missing");
  });
});
