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
const luis = guest(2, "Luis Pérez", { approx_age: 34, borough: { id: 1, name: "Coyoacán" } });
const carlos = guest(null, "Carlos Díaz");

const patchCalls = (fetchMock, id) => callsTo(fetchMock, "PATCH", `/guests/${id}`);
const lastBody = (calls) => JSON.parse(calls[calls.length - 1][1].body);

async function open(path = "/search", guests = [ana, luis]) {
  const backend = createFakeBackend({ searchGuests: guests, pageSize: 20 });
  const user = userEvent.setup();
  renderApp(path);
  await screen.findByRole("heading", { name: guests[0].full_name });
  return { ...backend, user };
}

describe("edición rápida de edad y alcaldía", () => {
  it("cada invitado registrado la ofrece y los sin revisar no", async () => {
    await open("/search?scope=both", [ana, carlos]);
    expect(screen.getByRole("button", { name: "Editar edad y alcaldía de Ana López" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Editar edad y alcaldía de Carlos/ })).not.toBeInTheDocument();
  });

  it("guarda la edad y la alcaldía, cierra el formulario y actualiza la tarjeta", async () => {
    const { user, fetchMock } = await open();
    await user.click(screen.getByRole("button", { name: "Editar edad y alcaldía de Ana López" }));
    const form = screen.getByRole("form", { name: "Edad y alcaldía de Ana López" });
    await user.type(within(form).getByLabelText("Edad aproximada"), "28");
    await user.selectOptions(within(form).getByLabelText("Alcaldía"), "Tlalpan");
    await user.click(within(form).getByRole("button", { name: "Guardar" }));

    await waitFor(() => expect(patchCalls(fetchMock, 1)).toHaveLength(1));
    expect(lastBody(patchCalls(fetchMock, 1))).toEqual({ approx_age: 28, borough_id: 2 });
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edad y alcaldía de Ana López" })).not.toBeInTheDocument());
    // La lista se vuelve a pedir y muestra los datos nuevos.
    const card = (await screen.findByRole("heading", { name: "Ana López" })).closest("article");
    await waitFor(() => expect(card).toHaveTextContent("Tlalpan"));
    expect(callsTo(fetchMock, "GET", "/search/guests").length).toBeGreaterThan(1);
  });

  it("parte de los datos actuales y dejar vacío un campo lo borra", async () => {
    const { user, fetchMock } = await open();
    await user.click(screen.getByRole("button", { name: "Editar edad y alcaldía de Luis Pérez" }));
    const form = screen.getByRole("form", { name: "Edad y alcaldía de Luis Pérez" });
    expect(within(form).getByLabelText("Edad aproximada")).toHaveValue(34);
    expect(within(form).getByLabelText("Alcaldía")).toHaveValue("1");

    await user.clear(within(form).getByLabelText("Edad aproximada"));
    await user.selectOptions(within(form).getByLabelText("Alcaldía"), "");
    await user.click(within(form).getByRole("button", { name: "Guardar" }));

    await waitFor(() => expect(patchCalls(fetchMock, 2)).toHaveLength(1));
    expect(lastBody(patchCalls(fetchMock, 2))).toEqual({ approx_age: null, borough_id: null });
  });

  it("Cancelar cierra el formulario sin guardar nada", async () => {
    const { user, fetchMock } = await open();
    await user.click(screen.getByRole("button", { name: "Editar edad y alcaldía de Ana López" }));
    await user.type(screen.getByLabelText("Edad aproximada"), "40");
    await user.click(screen.getByRole("button", { name: "Cancelar" }));

    expect(screen.queryByRole("form", { name: "Edad y alcaldía de Ana López" })).not.toBeInTheDocument();
    expect(patchCalls(fetchMock, 1)).toHaveLength(0);
  });

  it("si la API rechaza el dato muestra el motivo y deja el formulario abierto", async () => {
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: "Editar edad y alcaldía de Ana López" }));
    const form = screen.getByRole("form", { name: "Edad y alcaldía de Ana López" });
    const age = within(form).getByLabelText("Edad aproximada");
    age.removeAttribute("max"); // el navegador ya frena el valor; aquí se prueba la respuesta del servidor
    await user.type(age, "150");
    await user.click(within(form).getByRole("button", { name: "Guardar" }));

    expect(await within(form).findByRole("alert")).toHaveTextContent("La edad no puede ser mayor a 120");
    expect(screen.getByRole("form", { name: "Edad y alcaldía de Ana López" })).toBeInTheDocument();
  });
});
