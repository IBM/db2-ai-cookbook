import { useEffect, useState } from "react";
import axios from "axios";
import ThemeSwitcher from "./ThemeSwitcher";
import './Header.css'; // Import the CSS file

type Check = { name: string; ok: boolean; detail: string };
type Health = { checked_at: string | null; checks?: Check[] };

// One line from the last healthcheck.sh run, refreshed every minute.
const healthLine = (h: Health) => {
  if (!h.checked_at) return "Last check: not run yet";
  const when = h.checked_at.replace("T", " ").slice(0, 16) + " UTC";
  const checks = h.checks ?? [];
  const failed = checks.filter((c) => !c.ok).map((c) => c.name);
  return `Last check: ${when} · ` +
    (failed.length ? `failing: ${failed.join(", ")}` : `all ${checks.length} OK`);
};

const Header = () => {
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    const load = () => axios.get("/api/health").then((r) => setHealth(r.data)).catch(() => {});
    load();
    const id = setInterval(load, 60000);
    return () => clearInterval(id);
  }, []);

  return (
    <header className="header">
      <h1>Db2 X Q's</h1>
      <p>The style of your life</p>
      {health && (
        <small
          className="health"
          title={(health.checks ?? []).map((c) => `${c.ok ? "✓" : "✗"} ${c.name} — ${c.detail}`).join("\n")}
        >
          {healthLine(health)}
        </small>
      )}

      <div className="theme-switcher">
        <ThemeSwitcher />
      </div>
    </header>
  );
};

export default Header;
