import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { createFakeBackend, callsTo } from "../../test/fakeBackend.js";
import { renderApp } from "../../test/renderApp.jsx";
import { activeFilterCount, monthsText, readFilters, toExportFilters } from "./filters.js";

const guest = (id, name, overrides = {}) => ({
  id,
  full_name: name,
  status: "reviewed",
  categories: [],
  approx_age: null,
  borough: null,
  contact_count: 0,
  contact_types: [],
  last_participation_at: null,
  months_since_last: null,
  recontact_level: null,
  participations: [],
  ...overrides,
});

const reciente = guest(1, "Rita Reciente", {
  last_participation_at: "2026-09-10T12:00:00+00:00", months_since_last: 1, recontact_level: "recent",
});
const ambar = guest(2, "Aldo Ámbar", {
  last_participation_at: "2026-03-30T12:00:00+00:00", months_since_last: 7, recontact_level: "amber",
});
const rojo = guest(3, "Rosa Roja", {
  last_participation_at: "2025-01-10T12:00:00+00:00", months_since_last: 21, recontact_level: "red",
});
const sinFecha = guest(4, "Sara Sin Fecha");
const sinRevisar = guest(null, "Carlos Díaz", { status: "unreviewed" });

const lastSearch = (fetchMock, path = "/search/guests") => {
  const calls = callsTo(fetchMock, "GET", path);
  return new URLSearchParams(calls[calls.length - 1][0].split("?")[1] || "");
};

describe("insignia de re-contacto en la tarjeta del invitado", () => {
  it("muestra el nivel con texto (no solo color) y la última participación con su antigüedad", async () => {
    createFakeBackend({ searchGuests: [reciente, ambar, rojo], pageSize: 20 });
    renderApp("/search");

    const card = (name) => screen.findByRole("heading", { name }).then((h) => h.closest("article"));

    const recent = await card("Rita Reciente");
    expect(within(recent).getByText("Reciente")).toHaveClass("recontact-recent");
    expect(recent).toHaveTextContent("Última participación: 10 sep 2026 (hace 1 mes)");

    const amber = await card("Aldo Ámbar");
    expect(within(amber).getByText("6 meses o más sin salir")).toHaveClass("recontact-amber");
    expect(amber).toHaveTextContent("(hace 7 meses)");

    const red = await card("Rosa Roja");
    expect(within(red).getByText("12 meses o más sin salir")).toHaveClass("recontact-red");
    expect(red).toHaveTextContent("(hace 21 meses)");
  });

  it("sin última participación o sin revisar no lleva insignia", async () => {
    createFakeBackend({ searchGuests: [sinFecha, sinRevisar], pageSize: 20 });
    renderApp("/search?scope=both");

    const dated = (await screen.findByRole("heading", { name: "Sara Sin Fecha" })).closest("article");
    const unreviewed = (await screen.findByRole("heading", { name: "Carlos Díaz" })).closest("article");
    for (const card of [dated, unreviewed]) {
      expect(card.querySelector(".recontact")).toBeNull();
      expect(card).not.toHaveTextContent("Última participación");
    }
  });
});

describe("filtro «Sin salir hace»", () => {
  it("se envía a la API al elegirlo y se quita al volver a «Cualquiera»", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [rojo], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await screen.findByRole("heading", { name: "Rosa Roja" });
    expect(lastSearch(fetchMock).has("not_seen_months")).toBe(false);

    const select = screen.getByLabelText("Sin salir hace");
    await user.selectOptions(select, "12");
    await waitFor(() => expect(lastSearch(fetchMock).get("not_seen_months")).toBe("12"));

    await user.selectOptions(select, "");
    await waitFor(() => expect(lastSearch(fetchMock).has("not_seen_months")).toBe(false));
  });

  it("viene de la URL y cuenta como filtro activo", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [rojo], pageSize: 20 });
    renderApp("/search?not_seen_months=6");
    await screen.findByRole("heading", { name: "Rosa Roja" });
    expect(lastSearch(fetchMock).get("not_seen_months")).toBe("6");
    expect(screen.getByLabelText("Sin salir hace")).toHaveValue("6");
    expect(screen.getByRole("button", { name: "Filtros (1)" })).toBeInTheDocument();
  });

  it("solo existe en la vista por invitado y no se manda a la búsqueda de videos", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [rojo], searchVideos: [], pageSize: 20 });
    renderApp("/search?view=videos&not_seen_months=12");
    await waitFor(() => expect(callsTo(fetchMock, "GET", "/search/videos").length).toBeGreaterThan(0));

    expect(screen.queryByLabelText("Sin salir hace")).not.toBeInTheDocument();
    expect(lastSearch(fetchMock, "/search/videos").has("not_seen_months")).toBe(false);
    expect(screen.queryByRole("button", { name: /^Filtros \(/ })).not.toBeInTheDocument();
  });

  it("avisa que deja fuera a los sin revisar cuando el alcance los incluye", async () => {
    createFakeBackend({ searchGuests: [rojo], pageSize: 20 });
    renderApp("/search?scope=both&not_seen_months=12");
    expect(await screen.findByText(/solo cuenta a invitados registrados con participaciones revisadas/)).toBeInTheDocument();
  });

  it("no avisa en el alcance de revisados ni sin el filtro", async () => {
    createFakeBackend({ searchGuests: [rojo], pageSize: 20 });
    renderApp("/search?not_seen_months=12");
    await screen.findByRole("heading", { name: "Rosa Roja" });
    expect(screen.queryByText(/solo cuenta a invitados registrados/)).not.toBeInTheDocument();
  });
});

describe("filtros de la URL de re-contacto", () => {
  it("ignora valores que no son una de las opciones", () => {
    expect(readFilters(new URLSearchParams("not_seen_months=12")).not_seen_months).toBe("12");
    for (const bad of ["0", "7", "mucho", "-6", ""]) {
      expect(readFilters(new URLSearchParams(`not_seen_months=${bad}`)).not_seen_months).toBe("");
    }
  });

  it("cuenta el filtro por invitado pero no en la vista de videos", () => {
    expect(activeFilterCount(readFilters(new URLSearchParams("not_seen_months=24")))).toBe(1);
    expect(activeFilterCount(readFilters(new URLSearchParams("view=videos&not_seen_months=24")))).toBe(0);
  });

  it("se exporta como número solo cuando está elegido", () => {
    const base = { scope: "reviewed", q: "", category_ids: [], program_ids: [], has_contacts: "", contact_type_ids: [] };
    expect(toExportFilters({ ...base, not_seen_months: "12" }).not_seen_months).toBe(12);
    expect(toExportFilters({ ...base, not_seen_months: "" })).not.toHaveProperty("not_seen_months");
    expect(toExportFilters(base)).not.toHaveProperty("not_seen_months");
  });

  it("monthsText redacta la antigüedad", () => {
    expect(monthsText(0)).toBe("este mes");
    expect(monthsText(1)).toBe("hace 1 mes");
    expect(monthsText(17)).toBe("hace 17 meses");
  });
});
