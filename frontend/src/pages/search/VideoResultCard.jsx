import { Link } from "react-router-dom";

function formatDate(value) {
  if (!value) return "sin fecha";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "sin fecha";
  return date.toLocaleDateString("es-MX", { day: "numeric", month: "short", year: "numeric" });
}

// 3725 s → "1:02:05"; 125 s → "2:05".
function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return null;
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = String(seconds % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

// Los contactos están protegidos: solo se indica cuántos tiene, nunca sus valores.
function contactsText(count) {
  if (count === 0) return "sin contacto";
  return `${count} ${count === 1 ? "contacto oculto" : "contactos ocultos"} por seguridad`;
}

function GuestItem({ guest }) {
  const talent = guest.categories.join(", ");
  return (
    <li className={guest.reviewed ? "" : "unreviewed"}>
      <div>
        {guest.id ? <Link to={`/guests/${guest.id}`}>{guest.full_name}</Link> : <strong>{guest.full_name}</strong>}
        {!guest.reviewed && <span className="badge badge-unreviewed">Sin revisar</span>}
      </div>
      <div className="muted">{[talent || "talento sin dato", contactsText(guest.contact_count)].join(" · ")}</div>
    </li>
  );
}

export default function VideoResultCard({ video }) {
  const details = [
    formatDate(video.published_at),
    formatDuration(video.duration_seconds),
    video.program || (video.proposed_program && `${video.proposed_program} (propuesto)`),
    video.video_type,
    video.event_borough,
  ].filter(Boolean);

  return (
    <article className="result-card">
      <header className="result-head">
        <h3>
          <Link to={`/videos/${video.id}`}>{video.title}</Link>
        </h3>
      </header>
      <p className="muted result-meta">{details.join(" · ")}</p>
      <a
        href={`https://www.youtube.com/watch?v=${video.youtube_video_id}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        Ver en YouTube
      </a>

      <h4>{`Invitados (${video.guests.length})`}</h4>
      {video.guests.length === 0 ? (
        <p className="muted">Sin invitados registrados.</p>
      ) : (
        <ul className="result-participations">
          {video.guests.map((guest) => (
            <GuestItem key={guest.id ?? `candidate-${guest.full_name}`} guest={guest} />
          ))}
        </ul>
      )}
    </article>
  );
}
