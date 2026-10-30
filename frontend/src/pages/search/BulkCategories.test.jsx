import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { createFakeBackend, callsTo } from "../../test/fakeBackend.js";
import { renderApp } from "../../test/renderApp.jsx";

const guest = (id, name, overrides = {}) => ({
  id,
  full_name: name,
  status: id === null ? "unreviewed" : "reviewed",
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

const ana = guest(1, "Ana López");
const luis = guest(2, "Luis Pérez", { categories: [{ id: 2, name: "Cantante" }] });
const carlos = guest(null, "Carlos Díaz");

const bulkCalls = (fetchMock) => callsTo(fetchMock, "POST", "/guests/bulk/categories");
const bulkBody = (fetchMock) => {
  const calls = bulkCalls(fetchMock);
  return JSON.parse(calls[calls.length - 1][1].body);
};

async function open(path = "/search", guests = [ana, luis]) {
  const backend = createFakeBackend({ searchGuests: guests, pageSize: 20 });
  const user = userEvent.setup();
  renderApp(path);
  await screen.findByRole("heading", { name: guests[0].full_name });
  return { ...backend, user };
}

const bar = () => screen.getByRole("region", { name: "Categoría de los seleccionados" });

describe("selección de invitados", () => {
  it("cada invitado registrado tiene su casilla y los sin revisar no se pueden marcar", async () => {
    await open("/search?scope=both", [ana, carlos]);
    expect(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" })).not.toBeChecked();
    expect(screen.queryByRole("checkbox", { name: "Seleccionar a Carlos Díaz" })).not.toBeInTheDocument();
  });

  it("sin marcar solo ofrece seleccionar la página; al marcar aparecen la categoría y las acciones", async () => {
    const { user } = await open();
    expect(within(bar()).getByRole("button", { name: "Seleccionar la página" })).toBeInTheDocument();
    expect(within(bar()).queryByRole("button", { name: "Agregar" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" }));
    expect(within(bar()).getByText("1 seleccionado")).toBeInTheDocument();
    expect(within(bar()).getByRole("button", { name: "Agregar" })).toBeDisabled();
    expect(within(bar()).getByRole("button", { name: "Quitar" })).toBeDisabled();

    await user.selectOptions(within(bar()).getByLabelText("Categoría"), "Actor");
    expect(within(bar()).getByRole("button", { name: "Agregar" })).toBeEnabled();
  });

  it("«Seleccionar la página» marca solo los registrados y vuelve a quitarlos", async () => {
    const { user } = await open("/search?scope=both", [ana, luis, carlos]);
    await user.click(within(bar()).getByRole("button", { name: "Seleccionar la página" }));
    expect(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Seleccionar a Luis Pérez" })).toBeChecked();
    expect(within(bar()).getByText("2 seleccionados")).toBeInTheDocument();

    await user.click(within(bar()).getByRole("button", { name: "Quitar la selección de la página" }));
    expect(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" })).not.toBeChecked();
    expect(within(bar()).queryByText(/seleccionados?$/)).not.toBeInTheDocument();
  });

  it("Cancelar limpia la selección", async () => {
    const { user } = await open();
    await user.click(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" }));
    await user.click(within(bar()).getByRole("button", { name: "Cancelar" }));
    expect(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" })).not.toBeChecked();
  });

  it("al cambiar de búsqueda la selección se limpia", async () => {
    const { user } = await open();
    await user.click(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" }));
    await user.click(screen.getByRole("button", { name: "Ambos" }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" })).not.toBeChecked());
  });

  it("no existe en la vista por video", async () => {
    createFakeBackend({ searchGuests: [ana], searchVideos: [], pageSize: 20 });
    renderApp("/search?view=videos");
    await waitFor(() => expect(screen.getByText(/Ningún video|Todavía no hay videos/)).toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "Categoría de los seleccionados" })).not.toBeInTheDocument();
  });
});

describe("asignar una categoría en lote", () => {
  it("agrega la categoría a los marcados, avisa el resultado y actualiza la lista", async () => {
    const { user, fetchMock } = await open();
    await user.click(within(bar()).getByRole("button", { name: "Seleccionar la página" }));
    await user.selectOptions(within(bar()).getByLabelText("Categoría"), "Cantante");
    await user.click(within(bar()).getByRole("button", { name: "Agregar" }));

    await waitFor(() => expect(bulkCalls(fetchMock)).toHaveLength(1));
    expect(bulkBody(fetchMock)).toEqual({ guest_ids: [1, 2], category_id: 2, action: "add" });
    expect(await screen.findByRole("status")).toHaveTextContent("Categoría «Cantante» agregada a 1 invitado (1 ya la tenían).");
    // La lista se vuelve a pedir y la selección queda vacía.
    await waitFor(() => expect(callsTo(fetchMock, "GET", "/search/guests").length).toBeGreaterThan(1));
    expect(await screen.findByRole("checkbox", { name: "Seleccionar a Ana López" })).not.toBeChecked();
  });

  it("«Quitar» envía la acción de quitar", async () => {
    const { user, fetchMock } = await open();
    await user.click(screen.getByRole("checkbox", { name: "Seleccionar a Luis Pérez" }));
    await user.selectOptions(within(bar()).getByLabelText("Categoría"), "Cantante");
    await user.click(within(bar()).getByRole("button", { name: "Quitar" }));

    await waitFor(() => expect(bulkCalls(fetchMock)).toHaveLength(1));
    expect(bulkBody(fetchMock)).toEqual({ guest_ids: [2], category_id: 2, action: "remove" });
    expect(await screen.findByRole("status")).toHaveTextContent("Categoría «Cantante» quitada a 1 invitado.");
  });

  it("si la API responde un error lo muestra y conserva la selección", async () => {
    const { user } = await open();
    await user.click(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" }));
    // La categoría 99 no existe en la API simulada (se fuerza con una opción nueva).
    const select = within(bar()).getByLabelText("Categoría");
    const option = document.createElement("option");
    option.value = "99";
    option.textContent = "Inexistente";
    select.appendChild(option);
    await user.selectOptions(select, "99");
    await user.click(within(bar()).getByRole("button", { name: "Agregar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("La categoría 99 no existe");
    expect(screen.getByRole("checkbox", { name: "Seleccionar a Ana López" })).toBeChecked();
  });
});
