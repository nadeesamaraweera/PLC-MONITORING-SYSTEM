import { useState } from "react";
import { Label, Field, Btn } from "./ui";

const SIEMENS = [
  { id: "s7-1200", name: "Siemens S7-1200", rack: 0, slot: 1 },
  { id: "s7-1500", name: "Siemens S7-1500", rack: 0, slot: 1 },
  { id: "et200sp", name: "Siemens ET 200SP CPU", rack: 0, slot: 1 },
  { id: "s7-300", name: "Siemens S7-300", rack: 0, slot: 2 },
  { id: "s7-400", name: "Siemens S7-400", rack: 0, slot: 3 },
];

const EMPTY = { name: "", model: "s7-1200", ip: "", port: 102, rack: 0, slot: 1, db: 1 };
const isIp = (ip) => {
  const parts = ip.split(".");
  return parts.length === 4 && parts.every((p) => /^\d{1,3}$/.test(p) && Number(p) <= 255);
};

export default function AddPlcModal({ T, onSave, onClose }) {
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const set = (key) => (e) => setForm((current) => ({ ...current, [key]: e.target.value }));

  const onModel = (e) => {
    const model = SIEMENS.find((item) => item.id === e.target.value);
    if (model) setForm((current) => ({ ...current, model: model.id, rack: model.rack, slot: model.slot }));
  };

  const save = async () => {
    const port = Number(form.port);
    const rack = Number(form.rack);
    const slot = Number(form.slot);
    const db = Number(form.db);
    if (!form.name.trim()) return setError("Enter a machine name.");
    if (!isIp(form.ip.trim())) return setError("Enter a valid IPv4 address, e.g. 192.168.0.1.");
    if (!Number.isInteger(port) || port < 1 || port > 65535) return setError("Enter a TCP port from 1 to 65535.");
    if (!Number.isInteger(rack) || rack < 0 || rack > 7) return setError("Rack must be between 0 and 7.");
    if (!Number.isInteger(slot) || slot < 0 || slot > 31) return setError("Slot must be between 0 and 31.");
    if (!Number.isInteger(db) || db < 1 || db > 65535) return setError("DB number must be between 1 and 65535.");

    setSaving(true);
    setError("");
    try {
      await onSave({
        ...form,
        name: form.name.trim(),
        ip: form.ip.trim(),
        protocol: "s7",
        port,
        rack,
        slot,
        db,
      });
      onClose();
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  };

  const input = (key, text, props) => (
    <Label T={T} text={text}>
      <Field T={T} as="input" value={form[key]} onChange={set(key)} {...props} />
    </Label>
  );

  return (
    <div style={{
      position: "fixed", inset: 0, zIndex: 1000, background: "rgba(0,0,0,.65)",
      display: "flex", alignItems: "center", justifyContent: "center", padding: 16,
    }}>
      <div role="dialog" aria-modal="true" aria-label="Add new Siemens PLC" style={{
        background: "#12283a", color: "#fff", borderRadius: 12, padding: 24,
        width: "100%", maxWidth: 420, maxHeight: "90vh", overflowY: "auto",
        display: "flex", flexDirection: "column", gap: 14,
      }}>
        <h2 style={{ margin: 0 }}>Add Siemens PLC</h2>
        {input("name", "Machine name", { placeholder: "Machine 3", maxLength: 64 })}
        <Label T={T} text="PLC model">
          <Field T={T} value={form.model} onChange={onModel}>
            {SIEMENS.map((model) => <option key={model.id} value={model.id}>{model.name}</option>)}
          </Field>
        </Label>
        {input("ip", "IP address", { placeholder: "192.168.0.1" })}
        {input("port", "TCP port", { type: "number", min: 1, max: 65535 })}
        {input("rack", "Rack", { type: "number", min: 0, max: 7 })}
        {input("slot", "Slot", { type: "number", min: 0, max: 31 })}
        {input("db", "Data block (DB) number", { type: "number", min: 1, max: 65535 })}
        <p style={{ margin: 0, fontSize: ".82rem", color: "#bdcbd5" }}>
          Read-only: DBW0–DBW18 are shown as D10–D19. S7-1200/1500 may require PUT/GET access;
          optimized DBs are not supported.
        </p>
        {error && <div role="alert" style={{ color: "#ff8a80" }}>{error}</div>}
        <div style={{ display: "flex", gap: 12, justifyContent: "flex-end" }}>
          <Btn T={T} onClick={onClose} disabled={saving}>Cancel</Btn>
          <Btn T={T} primary onClick={save} disabled={saving}>{saving ? "Saving..." : "Add machine"}</Btn>
        </div>
      </div>
    </div>
  );
}
