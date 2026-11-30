import { NUM } from "../config";

/* Overview page: one card per machine - status, last values, outputs. Click a card to open that machine. */
export default function Overview({ T, machines, onOpen }) {
  const S = {
    wrap: { padding: "20px 20px 0" },
    h2: { margin: "0 0 14px", fontSize: "1.3rem", fontWeight: 700 },
    grid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 16 },
    empty: { padding: 24, color: T.mute },
  };

  if (!machines.length) {
    return <div style={S.empty}>No machines found. Is the Python backend running?</div>;
  }

  return (
    <section style={S.wrap}>
      <h2 style={S.h2}>Overview</h2>
      <div style={S.grid}>
        {machines.map((m) => (
          <MachineCard key={m.id} T={T} m={m} onOpen={onOpen} />
        ))}
      </div>
    </section>
  );
}

function MachineCard({ T, m, onOpen }) {
  const on = !!m.connected;
  const S = {
    card: {
      textAlign: "left", cursor: "pointer", font: "inherit", color: T.ink,
      background: `linear-gradient(160deg, ${T.panel}, ${T.bg})`,
      border: `1px solid ${m.error ? T.err : T.line}`, borderRadius: 14, padding: 16,
      boxShadow: T.shadow, display: "flex", flexDirection: "column", gap: 10,
    },
    top: { display: "flex", alignItems: "center", gap: 8 },
    dot: { width: 10, height: 10, borderRadius: "50%", background: on ? T.on : T.mute, flex: "none" },
    name: { fontWeight: 700, fontSize: "1.1rem", marginRight: "auto" },
    status: { fontSize: ".85rem", color: on ? T.on : T.mute, fontWeight: 600 },
    ip: { fontSize: ".8rem", color: T.mute },
    err: { fontSize: ".8rem", color: T.err },
    vals: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 },
    val: { background: T.panel2, borderRadius: 8, padding: "6px 10px" },
    k: { fontSize: ".75rem", color: T.mute },
    v: { ...NUM, fontSize: "1.3rem", fontWeight: 700 },
    outs: { display: "flex", gap: 6, flexWrap: "wrap" },
    chip: (high) => ({
      fontSize: ".75rem", fontWeight: 600, padding: "2px 8px", borderRadius: 99,
      background: high ? T.on : T.track, color: high ? T.onacc : T.mute,
    }),
  };

  return (
    <button style={S.card} onClick={() => onOpen(m.id)} aria-label={`Open ${m.name}`}>
      <div style={S.top}>
        <i style={S.dot} />
        <span style={S.name}>{m.name}</span>
        <span style={S.status}>{on ? (m.demo ? "Demo" : "Connected") : "Offline"}</span>
      </div>
      <div style={S.ip}>{m.ip}{m.updated && on ? ` · ${m.updated}` : ""}</div>
      {m.error && <div style={S.err}>{m.error}</div>}
      <div style={S.vals}>
        {Object.entries(m.d || {}).map(([k, v]) => (
          <div key={k} style={S.val}>
            <div style={S.k}>{k}</div>
            <div style={S.v}>{on && v != null ? v : "--"}</div>
          </div>
        ))}
      </div>
      <div style={S.outs}>
        {Object.entries(m.y || {}).map(([k, v]) => (
          <span key={k} style={S.chip(on && !!v)}>{k} {on ? (v ? "ON" : "OFF") : "--"}</span>
        ))}
      </div>
    </button>
  );
}