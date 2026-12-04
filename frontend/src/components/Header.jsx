import { useEffect, useState } from "react";
import { LOGO_SRC, NUM } from "../config";

/* Header: logo, machine dropdown (Overview / Machine 1 / Machine 2 ...), status pill, clock.
   Status comes from the machines list (/api/overview), so it works on every page. */
export default function Header({ machines = [], selectedId = 1, onSelect, onAddMachine }) {
  const [clock, setClock] = useState(new Date());

  // the clock has its own state, so only the header re-renders every second
  useEffect(() => {
    const c = setInterval(() => setClock(new Date()), 1000);
    return () => clearInterval(c);
  }, []);

  const list = machines.length ? machines : [{ id: 1, name: "Machine 1", connected: false }];
  const overview = selectedId === "overview";
  const sel = machines.find((m) => m.id === selectedId);
  const online = machines.filter((m) => m.connected).length;
  const isOn = overview ? online > 0 : !!sel?.connected;

  let statusText;
  if (!machines.length) statusText = "PLC not connected";
  else if (overview) statusText = `${online}/${machines.length} machines online`;
  else if (sel?.connected) statusText = `Connected${sel.demo ? " (demo)" : ""} · ${sel.updated ?? "-"}`;
  else statusText = "PLC not connected";

  const S = {
    top: {
      position: "sticky", top: 0, zIndex: 5, width: "100%",
      background: "linear-gradient(100deg, #ffffff 0%, #eef4f8 22%, #9dbccd 48%, #2a5670 74%, #0f2c3d 100%)",
      boxShadow: "0 4px 18px rgba(0,0,0,.25)",
    },
    topLine: { height: 2, background: "linear-gradient(90deg, #f2b134, #ffd36b 40%, #14a6c9 100%)" },
    bar: { display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap", padding: "8px 20px" },
    brand: { display: "flex", alignItems: "center", gap: 12, marginRight: "auto" },
    logo: { height: "clamp(60px, 9vw, 88px)", width: "auto", maxWidth: 260, margin: "-8px 0", objectFit: "contain", display: "block", flex: "none" },
    title: {
      margin: 0, fontFamily: '"Rajdhani", "Barlow Condensed", sans-serif', fontSize: "2rem", fontWeight: 700,
      lineHeight: 1.05, color: "#0b2a3a", letterSpacing: 3, textTransform: "uppercase",
      textShadow: "0 1px 0 rgba(255,255,255,.6)",
    },
    subtitle: {
      margin: "2px 0 0", fontFamily: '"Barlow Condensed", "Arial Narrow", sans-serif', fontSize: "1rem",
      fontWeight: 600, letterSpacing: 1.5, textTransform: "uppercase", color: "#2f5568",
    },
    select: {
      background: "rgba(255,255,255,.92)", border: "1px solid rgba(0,0,0,.2)", borderRadius: 8,
      padding: "8px 12px", fontSize: ".95rem", fontWeight: 600, color: "#0b2a3a", cursor: "pointer",
    },
    add: {
      background: "#0a6c8c", border: "1px solid #0a6c8c", borderRadius: 8,
      padding: "8px 12px", fontSize: ".95rem", fontWeight: 600, color: "#fff", cursor: "pointer",
    },
    pill: {
      display: "flex", alignItems: "center", gap: 9, color: "#fff", fontSize: ".9rem",
      background: "rgba(255,255,255,.12)", border: "1px solid rgba(255,255,255,.3)",
      borderRadius: 99, padding: "7px 16px", backdropFilter: "blur(6px)",
    },
    dot: {
      width: 9, height: 9, borderRadius: "50%", background: isOn ? "#3ddc97" : "#f2b134",
      boxShadow: isOn ? "0 0 0 4px rgba(61,220,151,.3)" : "none",
    },
    clock: { ...NUM, fontSize: "1.4rem", fontWeight: 500, color: "#fff", minWidth: 90, textAlign: "right", letterSpacing: 0.5 },
  };

  return (
    <div style={S.top}>
      <div style={S.bar}>
        <div style={S.brand}>
          <img style={S.logo} src={LOGO_SRC} alt="Sri Luck Automation" />
          <div>
            <h1 style={S.title}>Sri Luck Automation</h1>
            <p style={S.subtitle}>PLC Monitor{!overview && sel ? " · " + sel.name : ""}</p>
          </div>
        </div>

        <select
          style={S.select}
          value={selectedId}
          onChange={(e) => onSelect?.(e.target.value === "overview" ? "overview" : Number(e.target.value))}
          aria-label="Select machine"
        >
          <option value="overview">Overview (all machines)</option>
          {list.map((m) => (
            <option key={m.id} value={m.id}>
              {m.connected ? "● " : "○ "}{m.name}
            </option>
          ))}
        </select>

        <button type="button" style={S.add} onClick={onAddMachine}>Add Siemens PLC</button>

        <div style={S.pill}>
          <i style={S.dot} />
          <span>{statusText}</span>
        </div>
        <div style={S.clock}>{clock.toLocaleTimeString("en-GB")}</div>
      </div>
      <div style={S.topLine} />
    </div>
  );
}