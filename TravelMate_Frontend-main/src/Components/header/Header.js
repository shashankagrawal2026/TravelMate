import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import "./Header.css";

// Shared floating glass navigation bar (used on every page).
// The switch toggles dark mode and remembers the choice in localStorage.
const THEME_KEY = "travelmate-theme";

const Header = () => {
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved) return saved === "dark";
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  });

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
  }, [dark]);

  return (
    <header className="nav-glass glass">
      <Link to="/" className="nav-brand" aria-label="TravelMate home">
        <img src="/images/logo_main.png" alt="TravelMate" className="nav-logo" />
      </Link>

      <p className="nav-title">Your Personal Travel Guide</p>

      <div className="nav-actions">
        <button type="button" className="btn-glass">Register</button>
        <button type="button" className="btn-accent">Login</button>
        <button
          type="button"
          className="theme-toggle"
          role="switch"
          aria-checked={dark}
          aria-label="Dark mode"
          title={dark ? "Switch to light mode" : "Switch to dark mode"}
          onClick={() => setDark((d) => !d)}
        >
          <span className="theme-toggle-knob" aria-hidden="true">{dark ? "☾" : "☀"}</span>
        </button>
      </div>
    </header>
  );
};

export default Header;
