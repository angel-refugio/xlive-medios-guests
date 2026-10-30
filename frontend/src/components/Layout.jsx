import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";

const LINKS = [
  { to: "/search", label: "Buscar" },
  { to: "/catalogs", label: "Catálogos" },
  { to: "/guests", label: "Invitados" },
  { to: "/videos", label: "Videos" },
  { to: "/staging", label: "Staging Review" },
];

// Logo + nombre. El logo solo aparece si existe frontend/public/logo.png (pendiente de recibirlo).
function Brand() {
  const [logoOk, setLogoOk] = useState(false);
  return (
    <span className="brand">
      <img
        className="brand-logo"
        src="/logo.png"
        alt=""
        hidden={!logoOk}
        onLoad={() => setLogoOk(true)}
      />
      <span className="brand-text">
        <span className="brand-main">X LIVE</span>
        <span className="brand-sub">MEDIOS</span>
      </span>
    </span>
  );
}

function UserIcon() {
  return (
    <svg className="user-icon" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
      <circle cx="12" cy="8" r="4" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M4 21c0-4 3.6-7 8-7s8 3 8 7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

export default function Layout() {
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    <div className="layout">
      <div className="topstrip">
        <span className="panel-pill">
          <span className="pulse-dot" aria-hidden="true" />
          X Live Medios · Panel
        </span>
        <span className="strip-user">
          <UserIcon />
          {user?.username}
        </span>
      </div>
      <header className="navwrap">
        <div className="topbar">
          <Brand />
          <nav id="main-nav" className={menuOpen ? "open" : ""} aria-label="Navegación principal">
            {LINKS.map((link) => (
              <NavLink key={link.to} to={link.to} onClick={() => setMenuOpen(false)}>
                {link.label}
              </NavLink>
            ))}
          </nav>
          <div className="nav-actions">
            <button type="button" className="nav-cta" onClick={logout}>
              Salir
            </button>
            <button
              type="button"
              className="nav-toggle"
              aria-label={menuOpen ? "Cerrar menú" : "Abrir menú"}
              aria-expanded={menuOpen}
              aria-controls="main-nav"
              onClick={() => setMenuOpen((open) => !open)}
            >
              <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                <path
                  d={menuOpen ? "M6 6l12 12M18 6L6 18" : "M4 7h16M4 12h16M4 17h16"}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                />
              </svg>
            </button>
          </div>
        </div>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
