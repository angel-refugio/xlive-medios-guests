import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { callsTo, createFakeBackend } from "../../test/fakeBackend.js";
import { renderApp } from "../../test/renderApp.jsx";

const video = {
  id: 1,
  youtube_video_id: "abc123",
  title: "Rock: Ana Pérez",
  description: null,
  published_at: null,
  source: "youtube",
  guest_status: "pending",
  video_type: null,
  program: null,
  event_borough: null,
  part_of_video_id: null,
};

const candidate = (overrides = {}) => ({
  id: 10,
  video_id: 1,
  extracted_name: "Ana Pérez",
  found_in_title: true,
  found_in_description: false,
  is_possible_group: false,
  category_match: null,
  category_is_new_suggestion: false,
  category_evidence: null,
  raw_confidence: 0.5,
  adjusted_confidence: 0.65,
  evidence: "Ana Pérez",
  extraction_method: "llm",
  status: "pending",
  linked_guest_id: null,
  reviewed_at: null,
  created_at: "2024-01-01T00:00:00Z",
  ...overrides,
});

// El catálogo simulado trae Actor (1) y Cantante (2).
async function open(candidates) {
  const backend = createFakeBackend({ videos: [video], guestCandidates: candidates });
  const user = userEvent.setup();
  renderApp("/staging/review");
  const card = await screen.findByRole("article", { name: "Rock: Ana Pérez" });
  return { ...backend, user, card };
}

const resolveBody = (fetchMock) => {
  const calls = callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve");
  return JSON.parse(calls[calls.length - 1][1].body);
};

const talent = (card, name = "Ana Pérez") => within(card).getByRole("combobox", { name: `Talento de ${name}` });

describe("talento del invitado en Staging Review", () => {
  it("cada invitado tiene su selector de talento, sin talento por defecto", async () => {
    const { card } = await open([candidate()]);
    expect(talent(card)).toHaveValue("");
    expect(within(talent(card)).getByRole("option", { name: "Cantante" })).toBeInTheDocument();
    expect(within(card).queryByText(/La IA propone/)).not.toBeInTheDocument();
  });

  it("un talento del catálogo que propone la IA queda preseleccionado y muestra su evidencia", async () => {
    const { card } = await open([
      candidate({ category_match: "Cantante", category_evidence: "Ana Pérez, cantante de Iztapalapa" }),
    ]);
    await waitFor(() => expect(talent(card)).toHaveValue("2"));
    expect(within(card).getByText("La IA propone: Cantante — «Ana Pérez, cantante de Iztapalapa»")).toBeInTheDocument();
    expect(within(card).queryByRole("checkbox", { name: /Crear/ })).not.toBeInTheDocument();
  });

  it("«Correcto» manda el talento propuesto que quien revisa dejó elegido", async () => {
    const { card, user, fetchMock } = await open([candidate({ category_match: "Cantante" })]);
    await waitFor(() => expect(talent(card)).toHaveValue("2"));
    await user.click(within(card).getByRole("button", { name: "Correcto" }));

    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10, category_id: 2 }]);
  });

  it("se puede cambiar el talento propuesto por otro, o dejarlo sin talento", async () => {
    const { card, user, fetchMock } = await open([candidate({ category_match: "Cantante" })]);
    await waitFor(() => expect(talent(card)).toHaveValue("2"));
    await user.selectOptions(talent(card), "Actor");
    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10, category_id: 1 }]);
  });

  it("dejarlo en «Sin talento» no manda ninguna categoría", async () => {
    const { card, user, fetchMock } = await open([candidate({ category_match: "Cantante" })]);
    await waitFor(() => expect(talent(card)).toHaveValue("2"));
    await user.selectOptions(talent(card), "");
    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10 }]);
  });

  it("elegir un talento a mano, sin propuesta de la IA, también se manda", async () => {
    const { card, user, fetchMock } = await open([candidate()]);
    await user.selectOptions(talent(card), "Actor");
    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10, category_id: 1 }]);
  });

  it("sin tocar nada y sin propuesta, el cuerpo no trae categorías (como antes)", async () => {
    const { card, user, fetchMock } = await open([candidate()]);
    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10 }]);
  });
});

describe("talento nuevo propuesto por la IA", () => {
  const proposal = { category_match: "Compositora", category_is_new_suggestion: true, category_evidence: "cantante y compositora" };

  it("no se crea solo: queda sin seleccionar hasta que quien revisa lo marca", async () => {
    const { card, user, fetchMock } = await open([candidate(proposal)]);
    expect(within(card).getByText("La IA propone un talento nuevo: «Compositora» — «cantante y compositora»")).toBeInTheDocument();
    expect(talent(card)).toHaveValue("");
    expect(within(card).getByRole("checkbox", { name: "Crear «Compositora» y asignarla" })).not.toBeChecked();

    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10 }]);
  });

  it("al marcarlo manda la categoría nueva para crearla", async () => {
    const { card, user, fetchMock } = await open([candidate(proposal)]);
    await user.click(within(card).getByRole("checkbox", { name: "Crear «Compositora» y asignarla" }));
    await user.click(within(card).getByRole("button", { name: "Correcto" }));

    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10, new_category: "Compositora" }]);
  });

  it("elegir un talento del catálogo desmarca la creación (nunca van los dos)", async () => {
    const { card, user, fetchMock } = await open([candidate(proposal)]);
    const create = within(card).getByRole("checkbox", { name: "Crear «Compositora» y asignarla" });
    await user.click(create);
    expect(create).toBeChecked();

    await user.selectOptions(talent(card), "Cantante");
    expect(create).not.toBeChecked();
    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([{ candidate_id: 10, category_id: 2 }]);
  });

  it("marcar crear limpia el talento del catálogo que estuviera elegido", async () => {
    const { card, user } = await open([candidate(proposal)]);
    await user.selectOptions(talent(card), "Actor");
    await user.click(within(card).getByRole("checkbox", { name: "Crear «Compositora» y asignarla" }));
    expect(talent(card)).toHaveValue("");
  });
});

describe("varios invitados y quitar", () => {
  it("cada invitado manda su propio talento", async () => {
    const { card, user, fetchMock } = await open([
      candidate(),
      candidate({ id: 11, extracted_name: "Luis Soto", category_match: "Actor" }),
    ]);
    await user.selectOptions(talent(card), "Cantante");
    await waitFor(() => expect(talent(card, "Luis Soto")).toHaveValue("1"));
    await user.click(within(card).getByRole("button", { name: "Correcto" }));

    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    expect(resolveBody(fetchMock).guests).toEqual([
      { candidate_id: 10, category_id: 2 },
      { candidate_id: 11, category_id: 1 },
    ]);
  });

  it("un invitado quitado no manda talento y su selector queda desactivado", async () => {
    const { card, user, fetchMock } = await open([
      candidate({ category_match: "Cantante" }),
      candidate({ id: 11, extracted_name: "Luis Soto", category_match: "Actor" }),
    ]);
    await waitFor(() => expect(talent(card, "Luis Soto")).toHaveValue("1"));
    await user.click(within(card).getByRole("button", { name: "Quitar Luis Soto" }));
    expect(talent(card, "Luis Soto")).toBeDisabled();

    await user.click(within(card).getByRole("button", { name: "Correcto" }));
    await waitFor(() => expect(callsTo(fetchMock, "POST", "/staging/review/videos/1/resolve")).toHaveLength(1));
    const body = resolveBody(fetchMock);
    expect(body.guests).toEqual([{ candidate_id: 10, category_id: 2 }]);
    expect(body.reject_candidate_ids).toEqual([11]);
  });
});
