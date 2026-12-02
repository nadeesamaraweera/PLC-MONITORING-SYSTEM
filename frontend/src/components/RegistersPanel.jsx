import { Section } from "./ui";
import Gauge from "./Gauge";

export default function RegistersPanel({ T, data, active = {}, tags }) {
  // Max 5 gauges per row on wide screens. On smaller screens the cards
  // never shrink below 200px, so the row drops to 4, 3, 2 or 1 automatically.
  const GAP = 16;
  const grid = {
    display: "grid",
    gap: GAP,
    gridTemplateColumns: `repeat(auto-fill, minmax(max(200px, calc((100% - ${GAP * 4}px) / 5)), 1fr))`,
    padding: "14px 20px 22px",
  };
  return (
    <Section T={T} i={1} title="Data registers" note="Live values read from the PLC">
      <div style={grid}>
        {Object.entries(data?.d ?? {}).map(([k, v]) => (
          <Gauge key={k} T={T} name={k} value={v} alarm={!!active[k]} tag={tags ? tags.get(k) : undefined} />
        ))}
      </div>
    </Section>
  );
}