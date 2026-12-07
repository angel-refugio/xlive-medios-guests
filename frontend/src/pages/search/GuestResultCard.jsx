import { useState } from "react";
import { Link } from "react-router-dom";
import QuickEdit from "./QuickEdit.jsx";
import { RECONTACT_LABELS, monthsText } from "./filters.js";

const VISIBLE_PARTICIPATIONS = 3;

function formatDate(value) {
  if (!value) return "sin fecha";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "sin fecha";
  return date.toLocaleDateString("es-MX", { day: "numeric", month: "short", year: "numeric" });
}

// Los contactos están protegidos: aquí solo se muestran los tipos, nunca los valores.
function contactsLine(guest) {
  if (guest.status === "unreviewed") return "Contactos: se registran al revisar";
  if (guest.contact_count === 0) return "El invitado no tiene contacto";
  return `Contactos: ${guest.contact_types.join(", ")} (ocultos por seguridad)`;
}

function Participation({ item }) {
  const details = [item.program || (item.proposed_program && `${item.proposed_program} (propuesto)`), item.video_type, item.event_borough].filter(Boolean);
  return (
    <li className={item.reviewed ? "" : "unreviewed"}>
      <div>
        <strong>{item.title}</strong>
        {!item.reviewed && <span className="badge badge-unreviewed">Sin revisar</span>}
      </div>
      <div className="muted">{[formatDate(item.published_at), ...details].join(" · ")}</div>
      <a
        href={`https://www.youtube.com/watch?v=${item.youtube_video_id}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        Ver en YouTube
      </a>
    </li>
  );
}

export default function GuestResultCard({
  guest,
  selectable = false,
  selected = false,
  onToggle,
  boroughs = [],
  onSaved,
}) {
  const [showAll, setShowAll] = useState(false);
  const reviewed = guest.status === "reviewed";
  const shown = showAll ? guest.participations : guest.participations.slice(0, VISIBLE_PARTICIPATIONS);
  const hidden = guest.participations.length - shown.length;

  return (
    <article className={`result-card${reviewed ? "" : " unreviewed"}`}>
      <header className="result-head">
        {selectable && guest.id !== null && (
          <input
            type="checkbox"
            className="select-guest"
            checked={selected}
            onChange={() => onToggle(guest.id)}
            aria-label={`Seleccionar a ${guest.full_name}`}
          />
        )}
        <h3>{guest.id ? <Link to={`/guests/${guest.id}`}>{guest.full_name}</Link> : guest.full_name}</h3>
        <span className={`badge ${reviewed ? "badge-reviewed" : "badge-unreviewed"}`}>
          {reviewed ? "Revisado" : "Sin revisar"}
        </span>
      </header>

      <dl className="result-facts">
        <div>
          <dt>Talento</dt>
          <dd>{guest.categories.map((c) => c.name).join(", ") || "sin dato"}</dd>
        </div>
        <div>
          <dt>Edad</dt>
          <dd>{guest.approx_age ?? "sin dato"}</dd>
        </div>
        <div>
          <dt>Alcaldía</dt>
          <dd>{guest.borough?.name || "sin dato"}</dd>
        </div>
      </dl>

      {onSaved && guest.id !== null && <QuickEdit guest={guest} boroughs={boroughs} onSaved={onSaved} />}

      {guest.recontact_level && (
        <p className="result-recontact">
          <span className={`badge recontact recontact-${guest.recontact_level}`}>
            {RECONTACT_LABELS[guest.recontact_level]}
          </span>
          <span className="muted">
            {`Última participación: ${formatDate(guest.last_participation_at)} (${monthsText(guest.months_since_last)})`}
          </span>
        </p>
      )}

      <p className="result-contacts">{contactsLine(guest)}</p>

      {guest.participations.length === 0 ? (
        <p className="muted">Sin participaciones registradas.</p>
      ) : (
        <>
          <h4>{`Participaciones (${guest.participations.length})`}</h4>
          <ul className="result-participations">
            {shown.map((item) => (
              <Participation key={item.video_id} item={item} />
            ))}
          </ul>
          {hidden > 0 && (
            <button type="button" onClick={() => setShowAll(true)}>
              {`Mostrar ${hidden} más`}
            </button>
          )}
        </>
      )}
    </article>
  );
}
