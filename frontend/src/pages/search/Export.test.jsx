import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createFakeBackend, callsTo } from "../../test/fakeBackend.js";
import { renderApp } from "../../test/renderApp.jsx";
import { toExportFilters } from "./filters.js";

const ana = {
  id: 1, full_name: "Ana López", status: "reviewed", categories: [], approx_age: null, borough: null,
  contact_count: 0, contact_types: [], participations: [],
};

// jsdom no implementa la descarga: se simulan el blob y el clic en el enlace.
let downloads;
beforeEach(() => {
  downloads = [];
  URL.createObjectURL = vi.fn(() => "blob:fake");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function click() {
    downloads.push(this.download);
  });
});

const openDialog = async (user) => {
  await screen.findByRole("link", { name: "Ana López" });
  await user.click(screen.getByRole("button", { name: "Exportar" }));
  return screen.getByRole("dialog", { name: "Exportar resultados" });
};

describe("Exportar desde Buscar", () => {
  it("el botón Exportar abre una ventana con las dos opciones (CSV y PDF) y la contraseña", async () => {
    createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    const dialog = within(await openDialog(user));

    expect(dialog.getByRole("radio", { name: /CSV/ })).toBeChecked();
    expect(dialog.getByRole("radio", { name: /PDF/ })).not.toBeChecked();
    expect(dialog.getByLabelText("Contraseña del administrador")).toHaveAttribute("type", "password");
    expect(dialog.getByLabelText("Contraseña del administrador")).toHaveFocus();
    expect(dialog.getByText(/Se exportan los invitados/)).toBeInTheDocument();
  });

  it("exporta en el formato elegido con los filtros actuales y descarga el archivo", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search?scope=both&q=ana&program_ids=1&has_contacts=true&published_from=2024-01-01");
    const dialog = within(await openDialog(user));

    await user.click(dialog.getByRole("radio", { name: /PDF/ }));
    await user.type(dialog.getByLabelText("Contraseña del administrador"), "clave-correcta");
    await user.click(dialog.getByRole("button", { name: "Exportar" }));

    await waitFor(() => expect(downloads).toEqual(["xlive_guests_20261016.pdf"]));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const call = callsTo(fetchMock, "POST", "/export/search")[0];
    expect(call[0]).toBe("/api/export/search"); // sin contraseña en la URL
    expect(JSON.parse(call[1].body)).toEqual({
      view: "guests",
      format: "pdf",
      password: "clave-correcta",
      filters: {
        scope: "both", q: "ana", category_ids: [], program_ids: [1], has_contacts: true,
        contact_type_ids: [], published_from: "2024-01-01", published_to: null,
      },
    });
  });

  it("en la vista por video exporta videos", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], searchVideos: [], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search?view=videos");
    await screen.findByText("Todavía no hay videos en este alcance.");
    await user.click(screen.getByRole("button", { name: "Exportar" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(/Se exportan los videos/)).toBeInTheDocument();

    await user.type(dialog.getByLabelText("Contraseña del administrador"), "clave-correcta");
    await user.click(dialog.getByRole("button", { name: "Exportar" }));
    await waitFor(() => expect(downloads).toEqual(["xlive_videos_20261016.csv"]));
    expect(JSON.parse(callsTo(fetchMock, "POST", "/export/search")[0][1].body).view).toBe("videos");
  });

  it("con la contraseña incorrecta avisa, no descarga, limpia el campo y no cierra la sesión", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    const dialog = within(await openDialog(user));

    await user.type(dialog.getByLabelText("Contraseña del administrador"), "equivocada");
    await user.click(dialog.getByRole("button", { name: "Exportar" }));

    expect(await dialog.findByRole("alert")).toHaveTextContent("Contraseña incorrecta");
    expect(downloads).toEqual([]);
    expect(dialog.getByLabelText("Contraseña del administrador")).toHaveValue("");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ana López" })).toBeInTheDocument(); // la sesión sigue
  });

  it("sin contraseña no llama al servidor", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    const dialog = within(await openDialog(user));

    await user.click(dialog.getByRole("button", { name: "Exportar" }));
    expect(dialog.getByRole("alert")).toHaveTextContent("Escribe tu contraseña");
    expect(callsTo(fetchMock, "POST", "/export/search")).toHaveLength(0);
  });

  it("muestra el error del servidor, por ejemplo demasiados resultados", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    createFakeBackend({
      searchGuests: [ana],
      pageSize: 20,
      onRequest: (url) =>
        url.includes("/export/search")
          ? { ok: false, status: 422, json: async () => ({ detail: "Hay 9000 resultados y el máximo para exportar es 5000; acota los filtros" }) }
          : undefined,
    });
    const user = userEvent.setup();
    renderApp("/search");
    const dialog = within(await openDialog(user));

    await user.type(dialog.getByLabelText("Contraseña del administrador"), "clave-correcta");
    await user.click(dialog.getByRole("button", { name: "Exportar" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("acota los filtros");
    expect(dialog.getByRole("button", { name: "Exportar" })).toBeEnabled();
  });

  it("Cancelar y la tecla Esc cierran la ventana sin exportar", async () => {
    const { fetchMock } = createFakeBackend({ searchGuests: [ana], pageSize: 20 });
    const user = userEvent.setup();
    renderApp("/search");
    await openDialog(user);
    await user.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Exportar" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(callsTo(fetchMock, "POST", "/export/search")).toHaveLength(0);
  });
});

describe("toExportFilters", () => {
  it("convierte los filtros de la URL a los tipos que espera la API", () => {
    expect(
      toExportFilters({
        scope: "reviewed", q: "", category_ids: [2], program_ids: [], has_contacts: "false",
        contact_type_ids: [], published_from: "", published_to: "2024-12-31", page: 3, view: "videos",
      })
    ).toEqual({
      scope: "reviewed", q: null, category_ids: [2], program_ids: [], has_contacts: false,
      contact_type_ids: [], published_from: null, published_to: "2024-12-31",
    });
    expect(toExportFilters({ scope: "both", has_contacts: "", category_ids: [], program_ids: [], contact_type_ids: [] }).has_contacts).toBeNull();
  });
});
