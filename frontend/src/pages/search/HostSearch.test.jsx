import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { createFakeBackend } from "../../test/fakeBackend.js";
import { renderApp } from "../../test/renderApp.jsx";

const video = {
  id: 1,
  youtube_video_id: "abc",
  title: "Con las Estrellas: Rica Moca",
  published_at: "2025-02-01T00:00:00Z",
  duration_seconds: 100,
  program: null,
  proposed_program: "Estrellas",
  video_type: null,
  event_borough: null,
  guests: [],
  host_reviewed: false,
};

describe("Búsqueda por conductor", () => {
  it("elige conductor, marca los no revisados y exporta con contraseña", async () => {
    createFakeBackend({ searchVideos: [video] });
    URL.createObjectURL = () => "blob:x";
    URL.revokeObjectURL = () => {};
    renderApp("/search?view=hosts&scope=both");
    await screen.findByRole("option", { name: "DJ Rayas" });
    expect(screen.queryByLabelText("Programa")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Exportar" })).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Conductor"), "7");
    expect(await screen.findByText("Video no revisado · conductor propuesto")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: video.title })).toBeInTheDocument();
    expect(screen.getByText(/Estrellas \(propuesto\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Exportar" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Contraseña del administrador"), "mala");
    await userEvent.click(within(dialog).getByRole("button", { name: "Exportar" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Contraseña incorrecta");
  });
});
