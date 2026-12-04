"""PLC dashboard backend (multi-machine): FastAPI + pymodbus + python-snap7.

Run:  uvicorn main:app --reload --port 8000
      (other PCs on the network: uvicorn main:app --host 0.0.0.0 --port 8000)

Every endpoint takes an optional  ?machine=<id>  (default 1), so each machine
has its own connection, poll thread, CSV log and MySQL history.

Output control PIN (CHANGE IT):
      Windows cmd :   set PLC_CONTROL_PIN=4821
      PowerShell  :   $env:PLC_CONTROL_PIN="4821"
      then start uvicorn in the same window.
"""
import csv
import ipaddress
import io
import json
import os
import random
import secrets
import threading
import time
from collections import deque
from datetime import datetime

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from serial.tools import list_ports
from pymodbus.client import ModbusSerialClient, ModbusTcpClient
from snap7 import Client as Snap7Client
from openpyxl import Workbook
from openpyxl.styles import Font

import db

app = FastAPI(title="PLC Dashboard API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ---- Machines ----------------------------------------------------------------
# One entry per machine. Every PLC needs its OWN IP address on the network
# (set it in Visual PLC: Project Setting -> Communication -> Net -> Local IP).
# Optional per-machine keys:  "d_map": {...}  and  "y_map": {...}
# if a machine uses different registers than the defaults below.
MACHINES_CFG = [
    {"id": 1, "name": "Machine 1", "ip": "192.168.1.200", "tcp_port": 2000},
    {"id": 2, "name": "Machine 2", "ip": "192.168.1.201", "tcp_port": 2000},
]

# ---- Models shown in the dropdown -------------------------------------------
# d_base / y_base are added to the register numbers to get the real Modbus address.
#   Delta DVP : D0 = 0x1000 (4096), Y0 = 0x0500 (1280)
#   Delixi CDC5: D0 = 40000 (verified: D100 -> address 40100).
#               y_base is NOT verified yet (output coils).
MODELS = [
    {"id": "delixi-cdc5", "name": "Delixi CDC5 series", "baud": 9600, "parity": "N", "d_base": 40000, "y_base": 0},
    {"id": "delixi-cdi-e", "name": "Delixi CDI-E series", "baud": 9600, "parity": "N", "d_base": 0, "y_base": 0},
    {"id": "delixi-cdi-s", "name": "Delixi CDI-S series", "baud": 9600, "parity": "N", "d_base": 0, "y_base": 0},
    {"id": "delta-dvp", "name": "Delta DVP series", "baud": 9600, "parity": "E", "d_base": 0x1000, "y_base": 0x0500},
    {"id": "generic", "name": "Generic Modbus RTU", "baud": 9600, "parity": "N", "d_base": 0, "y_base": 0},
]

# ---- Default register map: PLC name -> register number (before the base) -----
DEFAULT_D_MAP = {
    "D10": 10, "D11": 11, "D12": 12, "D13": 13, "D14": 14,
    "D15": 15, "D16": 16, "D17": 17, "D20": 20, "D90": 90,
}
DEFAULT_Y_MAP = {"Y000": 0, "Y001": 1, "Y002": 2, "Y003": 3}   # must stay contiguous
S7_MODELS = {
    "s7-1200": "Siemens S7-1200",
    "s7-1500": "Siemens S7-1500",
    "et200sp": "Siemens ET 200SP CPU",
    "s7-300": "Siemens S7-300",
    "s7-400": "Siemens S7-400",
}
S7_D_MAP = {f"D{i + 10}": i * 2 for i in range(10)}

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(LOG_DIR, exist_ok=True)
MACHINES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "machines.json")
MACHINES_LOCK = threading.RLock()


class Machine:
    """Everything that belongs to one PLC: connection, state, poll thread, log."""

    def __init__(self, cfg):
        self.id = cfg["id"]
        self.name = cfg["name"]
        self.ip = cfg.get("ip", "")
        self.tcp_port = cfg.get("tcp_port", 2000)
        self.protocol = cfg.get("protocol", "modbus")
        self.model = cfg.get("model")
        self.rack = cfg.get("rack")
        self.slot = cfg.get("slot")
        self.db = cfg.get("db")
        self.d_map = cfg.get("d_map", DEFAULT_D_MAP)
        self.y_map = cfg.get("y_map", DEFAULT_Y_MAP)
        self.state = {"connected": False, "demo": False, "error": None, "model": self.model,
                      "protocol": self.protocol,
                      "d": {k: None for k in self.d_map},      # None = no value yet -> dashboard shows "--"
                      "y": {k: False for k in self.y_map}, "updated": None}
        self.port = None
        self.client = None
        self.stop = threading.Event()
        self.thread = None
        self.io_lock = threading.Lock()                  # one PLC request at a time (poll + write)
        self.conn = {"slave": 1, "y_base": 0, "demo": False}
        # CSV log (machine 1 keeps the old file name)
        suffix = "" if self.id == 1 else f"_m{self.id}"
        self.log_file = os.path.join(LOG_DIR, f"plc_log{suffix}.csv")
        self.log_state = {"active": False, "interval": 5}
        self.log_stop = threading.Event()
        self.log_thread = None
        self.file_lock = threading.Lock()

    @property
    def tcp_id(self):
        return f"TCP:{self.ip}:{self.tcp_port}"

    @property
    def s7_port_id(self):
        return f"S7:{self.ip}:{self.tcp_port}"

    def clear_values(self):
        self.state["d"] = {k: None for k in self.d_map}
        self.state["y"] = {k: False for k in self.y_map}

    def summary(self):
        return {
            "id": self.id, "name": self.name, "ip": self.ip, "protocol": self.protocol,
            "tcp_port": self.tcp_port, "rack": self.rack, "slot": self.slot, "db": self.db,
            "s7_port_id": self.s7_port_id if self.protocol == "s7" else None,
            "model_name": S7_MODELS.get(self.model, self.model), **self.state,
        }


def _load_saved_machines():
    if not os.path.exists(MACHINES_FILE):
        return []
    try:
        with open(MACHINES_FILE, encoding="utf-8") as f:
            configs = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise RuntimeError(f"Cannot load saved Siemens PLCs from {MACHINES_FILE}: {e}") from e
    if not isinstance(configs, list):
        raise RuntimeError(f"Saved Siemens PLC configuration must be a JSON list: {MACHINES_FILE}")
    return configs


def _save_machines(configs):
    temp_path = MACHINES_FILE + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(configs, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, MACHINES_FILE)
    except OSError:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


SAVED_S7_MACHINES = _load_saved_machines()
MACHINES = {c["id"]: Machine(c) for c in MACHINES_CFG}
for saved_cfg in SAVED_S7_MACHINES:
    if saved_cfg.get("protocol") != "s7" or saved_cfg["id"] in MACHINES:
        raise RuntimeError(f"Invalid or duplicate saved Siemens PLC configuration: {saved_cfg!r}")
    MACHINES[saved_cfg["id"]] = Machine(saved_cfg)


def get_machine(mid) -> Machine:
    with MACHINES_LOCK:
        m = MACHINES.get(mid)
    if m is None:
        raise HTTPException(404, f"Unknown machine {mid}.")
    return m


class ConnectRequest(BaseModel):
    model: str
    port: str            # Modbus, S7, or DEMO connection identifier
    baud: int = 9600
    parity: str = "N"    # N / E / O
    slave: int = 1


class S7MachineRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    model: str
    ip: str
    port: int = Field(default=102, ge=1, le=65535)
    rack: int = Field(ge=0, le=7)
    slot: int = Field(ge=0, le=31)
    db: int = Field(ge=1, le=65535)


def _call(fn, *args, slave, **kwargs):
    """pymodbus 3.10+ uses device_id=, older versions use slave=."""
    try:
        return fn(*args, device_id=slave, **kwargs)
    except TypeError:
        return fn(*args, slave=slave, **kwargs)


def decode_s7_words(payload, mapping=S7_D_MAP):
    required_size = max(mapping.values(), default=-2) + 2
    if len(payload) < required_size:
        raise IOError(f"Siemens DB read returned {len(payload)} bytes; expected at least {required_size}.")
    return {
        name: int.from_bytes(payload[offset:offset + 2], byteorder="big", signed=False)
        for name, offset in mapping.items()
    }


def poll_loop(m, slave, client, stop, demo, d_base, y_base):
    """Reads mapped values once per second and stores the result in m.state."""
    st = m.state
    y_names = list(m.y_map)
    while not stop.is_set():
        try:
            if demo:
                for k in m.d_map:
                    cur = st["d"][k] if st["d"][k] is not None else 50
                    st["d"][k] = max(0, cur + random.randint(-2, 2)) or 50
            elif m.protocol == "s7":
                with m.io_lock:
                    payload = client.db_read(m.db, 0, 20)
                    st["d"].update(decode_s7_words(payload, m.d_map))
            else:
                with m.io_lock:
                    if not client.connected:      # TCP can drop; this reconnects
                        client.connect()
                    for name, reg in m.d_map.items():
                        r = _call(client.read_holding_registers, d_base + reg, count=1, slave=slave)
                        if r.isError():
                            raise IOError(f"{name}: {r}")
                        st["d"][name] = r.registers[0]
                    first = y_base + m.y_map[y_names[0]]
                    r = _call(client.read_coils, first, count=len(y_names), slave=slave)
                    if not r.isError():
                        for i, name in enumerate(y_names):
                            st["y"][name] = bool(r.bits[i])
            st["error"] = None
            st["updated"] = time.strftime("%H:%M:%S")
        except Exception as e:  # keep running, show the error on the dashboard
            st["error"] = str(e)
            if m.protocol == "s7":
                st["connected"] = False
        stop.wait(1)


# ---- Basic endpoints ----------------------------------------------------------
@app.get("/api/models")
def models():
    return MODELS


@app.get("/api/machines")
def machines():
    with MACHINES_LOCK:
        return [m.summary() for m in MACHINES.values()]


@app.post("/api/machines")
def add_s7_machine(req: S7MachineRequest):
    name = req.name.strip()
    if not name:
        raise HTTPException(400, "Enter a machine name.")
    if req.model not in S7_MODELS:
        raise HTTPException(400, "Select a supported Siemens S7 model.")
    try:
        ip = str(ipaddress.IPv4Address(req.ip.strip()))
    except ipaddress.AddressValueError:
        raise HTTPException(400, "Enter a valid IPv4 address.")

    with MACHINES_LOCK:
        if any(m.protocol == "s7" and m.ip == ip and m.tcp_port == req.port for m in MACHINES.values()):
            raise HTTPException(409, "A Siemens PLC with this IP address and TCP port is already configured.")
        if any(m.name.casefold() == name.casefold() for m in MACHINES.values()):
            raise HTTPException(409, f"A machine named '{name}' already exists.")
        cfg = {
            "id": max(MACHINES, default=0) + 1,
            "name": name,
            "protocol": "s7",
            "model": req.model,
            "ip": ip,
            "tcp_port": req.port,
            "rack": req.rack,
            "slot": req.slot,
            "db": req.db,
            "d_map": S7_D_MAP,
            "y_map": {},
        }
        SAVED_S7_MACHINES.append(cfg)
        try:
            _save_machines(SAVED_S7_MACHINES)
        except OSError as e:
            SAVED_S7_MACHINES.pop()
            raise HTTPException(500, f"Could not save this PLC configuration: {e}")
        machine = Machine(cfg)
        MACHINES[machine.id] = machine
        return machine.summary()


@app.get("/api/overview")
def overview():
    with MACHINES_LOCK:
        return [m.summary() for m in MACHINES.values()]


@app.get("/api/ports")
def ports(machine: int = 1):
    m = get_machine(machine)
    if m.protocol == "s7":
        return [
            {"port": m.s7_port_id, "label": f"Siemens S7 - {m.name} ({m.ip}:{m.tcp_port})"},
            {"port": "DEMO", "label": "DEMO (test without a PLC)"},
        ]
    found = [{"port": p.device, "label": f"{p.device} - {p.description}"} for p in list_ports.comports()]
    found.append({"port": m.tcp_id, "label": f"Network - {m.name} ({m.ip}:{m.tcp_port})"})
    found.append({"port": "DEMO", "label": "DEMO (test without a PLC)"})
    return found


@app.post("/api/connect")
def connect(req: ConnectRequest, machine: int = 1):
    m = get_machine(machine)
    _disconnect(m)
    # the same real port / PLC cannot be used by two machines
    if req.port != "DEMO":
        with MACHINES_LOCK:
            others = list(MACHINES.values())
        for o in others:
            if o is not m and o.state["connected"] and o.port == req.port:
                raise HTTPException(409, f"{req.port} is already used by {o.name}.")
    mod = next((x for x in MODELS if x["id"] == req.model), None)
    d_base = mod["d_base"] if mod else 0
    y_base = mod["y_base"] if mod else 0
    m.state["model"] = req.model
    demo = req.port == "DEMO"
    client = None
    if not demo:
        if m.protocol == "s7":
            if req.model != m.model:
                raise HTTPException(400, "The selected Siemens model does not match this machine configuration.")
            if req.port != m.s7_port_id:
                raise HTTPException(400, "The selected address does not match this Siemens PLC configuration.")
            client = Snap7Client()
            try:
                client.connect(m.ip, m.rack, m.slot, tcp_port=m.tcp_port)
            except Exception as e:
                raise HTTPException(
                    400,
                    f"Cannot connect to {m.name} at {m.ip}:{m.tcp_port}: {e}. "
                    "For S7-1200/1500, verify PUT/GET access is enabled and the DB is not optimized.",
                )
        elif req.port.startswith("TCP:"):
            try:
                _, host, tcp_port = req.port.split(":")
                client = ModbusTcpClient(host, port=int(tcp_port), timeout=2)
            except ValueError:
                raise HTTPException(400, f"Bad network port '{req.port}'. Use TCP:IP:PORT, e.g. {m.tcp_id}")
            if not client.connect():
                raise HTTPException(
                    400,
                    f"Cannot reach {host}:{tcp_port}. Check: ping {host}, Wi-Fi off, "
                    "cable plugged in, and no other program holding the PLC connection.",
                )
        else:
            client = ModbusSerialClient(port=req.port, baudrate=req.baud, parity=req.parity,
                                        stopbits=1, bytesize=8, timeout=1)
            if not client.connect():
                raise HTTPException(400, f"Cannot open {req.port}. Is another program using it?")
    m.clear_values()
    if demo:
        m.state["y"] = {k: random.random() > 0.5 for k in m.y_map}   # demo starting point
    m.client = client
    m.port = req.port
    m.conn.update(slave=req.slave, y_base=y_base, demo=demo)
    m.state.update(connected=True, demo=demo, error=None, updated=None)
    m.stop = threading.Event()
    m.thread = threading.Thread(target=poll_loop, args=(m, req.slave, client, m.stop, demo, d_base, y_base),
                                daemon=True)
    m.thread.start()
    return {"ok": True}


def _disconnect(m: Machine):
    m.stop.set()
    if m.thread:
        m.thread.join(timeout=3)   # wait for the old poll thread to finish
        m.thread = None
    if m.client:
        if m.protocol == "s7":
            m.client.disconnect()
        else:
            m.client.close()
        m.client = None
    m.port = None
    m.state.update(connected=False, demo=False, error=None, updated=None)
    m.clear_values()               # gauges show "--" instead of old values
    with MACHINES_LOCK:
        other_machines = list(MACHINES.values())
    if not any(x.state["connected"] for x in other_machines):
        _tokens.clear()            # output control locks when no link is open


@app.post("/api/disconnect")
def disconnect(machine: int = 1):
    _disconnect(get_machine(machine))
    return {"ok": True}


@app.get("/api/data")
def data(machine: int = 1):
    m = get_machine(machine)
    return m.summary()


# ---- Output control (write coil) ---------------------------------------------
# Safety rules:
#   1. PIN needed to unlock; the unlock gives a token that expires after 5 minutes without use.
#   2. 5 wrong PINs -> locked out for 60 seconds.
#   3. After every write the output is READ BACK from the PLC and compared.
#   4. Every attempt (OK / FAIL / MISMATCH) is saved in logs/control_audit.csv.
CONTROL_PIN = os.environ.get("PLC_CONTROL_PIN", "1234")
CONTROL_IDLE_S = 300
if CONTROL_PIN == "1234":
    print("[WARNING] Output control is using the default PIN 1234. Set PLC_CONTROL_PIN to change it.")

_tokens = {}                 # token -> time it expires (one unlock works for all machines)
_fails = deque()             # times of wrong PIN attempts
_audit_lock = threading.Lock()
AUDIT_FILE = os.path.join(LOG_DIR, "control_audit.csv")
AUDIT_HEADER = ["Time", "Machine", "Client", "Output", "Requested", "Result", "Detail"]


class UnlockRequest(BaseModel):
    pin: str


class OutputRequest(BaseModel):
    name: str
    value: bool


def _audit(ip, machine_name, output, requested, result, detail=""):
    try:
        with _audit_lock:
            if os.path.exists(AUDIT_FILE) and os.path.getsize(AUDIT_FILE) > 0:
                with open(AUDIT_FILE, newline="", encoding="utf-8") as f:
                    first = next(csv.reader(f), [])
                if first != AUDIT_HEADER:   # old format -> keep it under another name
                    os.replace(AUDIT_FILE, os.path.join(LOG_DIR, f"control_audit_old_{time.strftime('%Y%m%d_%H%M%S')}.csv"))
            new = not os.path.exists(AUDIT_FILE) or os.path.getsize(AUDIT_FILE) == 0
            with open(AUDIT_FILE, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(AUDIT_HEADER)
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), machine_name, ip, output, requested, result, detail])
    except OSError as e:
        print(f"[audit] could not write: {e}")


def _ip(request: Request):
    return request.client.host if request.client else "?"


def _require_token(tok):
    now = time.time()
    exp = _tokens.get(tok)
    if not tok or exp is None or exp < now:
        _tokens.pop(tok, None)
        raise HTTPException(401, "Output control is locked. Enter the PIN to unlock.")
    _tokens[tok] = now + CONTROL_IDLE_S     # idle timer restarts on every use


@app.post("/api/control/unlock")
def control_unlock(req: UnlockRequest, request: Request):
    now = time.time()
    while _fails and now - _fails[0] > 60:
        _fails.popleft()
    if len(_fails) >= 5:
        raise HTTPException(429, "Too many wrong PINs. Wait 60 seconds and try again.")
    if not secrets.compare_digest(req.pin.encode(), CONTROL_PIN.encode()):
        _fails.append(now)
        _audit(_ip(request), "-", "-", "-", "UNLOCK FAIL", "wrong PIN")
        raise HTTPException(403, "Wrong PIN.")
    for t in [t for t, e in _tokens.items() if e < now]:
        _tokens.pop(t, None)
    token = secrets.token_hex(16)
    _tokens[token] = now + CONTROL_IDLE_S
    _audit(_ip(request), "-", "-", "-", "UNLOCK OK", "")
    return {"token": token, "idle_seconds": CONTROL_IDLE_S}


@app.post("/api/control/lock")
def control_lock(request: Request, x_control_token: str = Header(default="")):
    if _tokens.pop(x_control_token, None) is not None:
        _audit(_ip(request), "-", "-", "-", "LOCK", "")
    return {"ok": True}


@app.post("/api/output")
def write_output(req: OutputRequest, request: Request, machine: int = 1,
                 x_control_token: str = Header(default="")):
    m = get_machine(machine)
    if m.protocol == "s7":
        raise HTTPException(409, "Output control is disabled for Siemens PLCs until an output map is configured.")
    ip = _ip(request)
    _require_token(x_control_token)
    if req.name not in m.y_map:
        raise HTTPException(400, f"Unknown output {req.name}.")
    if not m.state["connected"]:
        raise HTTPException(409, f"{m.name} is not connected.")
    want = "ON" if req.value else "OFF"

    try:
        if m.conn["demo"]:
            m.state["y"][req.name] = req.value
            confirmed = req.value
        else:
            addr = m.conn["y_base"] + m.y_map[req.name]
            slave = m.conn["slave"]
            with m.io_lock:
                if m.client is None:
                    raise IOError("PLC is not connected")
                r = _call(m.client.write_coil, addr, req.value, slave=slave)
                if r.isError():
                    raise IOError(f"PLC rejected the write: {r}")
                time.sleep(0.05)
                rb = _call(m.client.read_coils, addr, count=1, slave=slave)   # read-back verify
                if rb.isError():
                    raise IOError(f"read-back failed: {rb}")
                confirmed = bool(rb.bits[0])
            m.state["y"][req.name] = confirmed
    except Exception as e:
        _audit(ip, m.name, req.name, want, "FAIL", str(e))
        raise HTTPException(502, f"PLC write failed: {e}")

    if confirmed != req.value:
        _audit(ip, m.name, req.name, want, "MISMATCH", f"PLC read back {'ON' if confirmed else 'OFF'}")
        raise HTTPException(
            409,
            f"{req.name} did not change (PLC read back {'ON' if confirmed else 'OFF'}). "
            "The PLC program may be controlling this output.",
        )
    _audit(ip, m.name, req.name, want, "OK", "")
    return {"ok": True, "name": req.name, "value": confirmed}


# ---- Data logging to CSV / Excel (one file per machine) ----------------------
class LogRequest(BaseModel):
    interval: int = 5   # seconds between saved rows


def _header(m):
    return ["Time", "Model"] + list(m.d_map) + list(m.y_map)


def _row_count(m):
    if not os.path.exists(m.log_file):
        return 0
    with open(m.log_file, encoding="utf-8") as f:
        return max(0, sum(1 for _ in f) - 1)


def _rotate_if_header_changed(m):
    """If the register maps changed, keep the old file under another name."""
    if not os.path.exists(m.log_file) or os.path.getsize(m.log_file) == 0:
        return
    with open(m.log_file, newline="", encoding="utf-8") as f:
        first = next(csv.reader(f), [])
    if first != _header(m):
        base = os.path.splitext(m.log_file)[0]
        os.replace(m.log_file, f"{base}_old_{time.strftime('%Y%m%d_%H%M%S')}.csv")


def _log_loop(m, interval, stop):
    """Appends one row to the CSV every `interval` seconds while the machine is connected."""
    st = m.state
    while not stop.is_set():
        if st["connected"] and st["updated"] and not st["error"] and all(v is not None for v in st["d"].values()):
            try:
                with m.file_lock:
                    _rotate_if_header_changed(m)
                    new = not os.path.exists(m.log_file) or os.path.getsize(m.log_file) == 0
                    with open(m.log_file, "a", newline="", encoding="utf-8") as f:
                        w = csv.writer(f)
                        if new:
                            w.writerow(_header(m))
                        w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), st["model"]]
                                   + [st["d"][k] for k in m.d_map]
                                   + [int(st["y"][k]) for k in m.y_map])
            except OSError as e:
                print(f"[log] row skipped (file busy?): {e}")
        stop.wait(interval)


@app.get("/api/log/status")
def log_status(machine: int = 1):
    m = get_machine(machine)
    return {**m.log_state, "rows": _row_count(m), "file": m.log_file}


@app.get("/api/log/preview")
def log_preview(limit: int = 15, machine: int = 1):
    """Last `limit` logged rows, newest first (for the table on the dashboard)."""
    m = get_machine(machine)
    limit = max(1, min(limit, 200))
    header, rows = _header(m), []
    with m.file_lock:
        if os.path.exists(m.log_file):
            with open(m.log_file, newline="", encoding="utf-8") as f:
                reader = csv.reader(f)
                header = next(reader, header)
                rows = list(deque(reader, maxlen=limit))
    rows.reverse()
    return {"header": header, "rows": rows}


@app.post("/api/log/start")
def log_start(req: LogRequest, machine: int = 1):
    m = get_machine(machine)
    m.log_stop.set()
    m.log_stop = threading.Event()
    interval = max(1, min(req.interval, 3600))
    m.log_state.update(active=True, interval=interval)
    m.log_thread = threading.Thread(target=_log_loop, args=(m, interval, m.log_stop), daemon=True)
    m.log_thread.start()
    return log_status(machine)


@app.post("/api/log/stop")
def log_stop(machine: int = 1):
    m = get_machine(machine)
    m.log_stop.set()
    m.log_state["active"] = False
    return log_status(machine)


@app.post("/api/log/clear")
def log_clear(machine: int = 1):
    m = get_machine(machine)
    with m.file_lock:
        if os.path.exists(m.log_file):
            os.remove(m.log_file)
    return log_status(machine)


def _to_number(x):
    try:
        return int(x)
    except ValueError:
        return x


@app.get("/api/log/download")
def log_download(format: str = "xlsx", machine: int = 1):
    m = get_machine(machine)
    if _row_count(m) == 0:
        raise HTTPException(404, f"No logged data yet for {m.name}. Connect a PLC (or DEMO) and start logging first.")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = f"plc_log_m{m.id}_{stamp}"
    if format == "csv":
        return FileResponse(m.log_file, media_type="text/csv", filename=f"{base}.csv")

    wb = Workbook()
    ws = wb.active
    ws.title = m.name[:31]
    with m.file_lock, open(m.log_file, newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.reader(f)):
            if i == 0:
                ws.append(row)
                continue
            try:
                t = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")   # real Excel datetime
            except ValueError:
                t = row[0]
            ws.append([t, row[1]] + [_to_number(x) for x in row[2:]])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for c in ws["A"][1:]:
        c.number_format = "yyyy-mm-dd hh:mm:ss"
    ws.freeze_panes = "A2"
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 24
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{base}.xlsx"'},
    )


# ---- MySQL logging -----------------------------------------------------------
# Saves the live values of every connected machine to MySQL every DB_INTERVAL
# seconds (real PLC only, DEMO data is not saved). If MySQL is not available
# the dashboard keeps working.
DB_INTERVAL = 5


def _db_loop():
    while True:
        for m in MACHINES.values():
            st = m.state
            if st["connected"] and not st["demo"] and st["updated"] and not st["error"]:
                d = {k: v for k, v in st["d"].items() if v is not None}
                if not d:
                    continue
                try:
                    db.insert(m.id, st["model"], d, dict(st["y"]))
                except Exception as e:
                    print(f"[mysql] insert failed ({m.name}): {e}")
        time.sleep(DB_INTERVAL)


@app.get("/api/history")
def history(tag: str, machine: int = 1, limit: int = 500):
    """Saved MySQL values of one tag for one machine, oldest first (for history graphs)."""
    m = get_machine(machine)
    try:
        return db.history(m.id, tag, max(1, min(limit, 5000)))
    except Exception as e:
        raise HTTPException(503, f"MySQL not available: {e}")


@app.on_event("startup")
def _start_db():
    try:
        db.init()
        print("[mysql] ready")
    except Exception as e:
        print(f"[mysql] NOT available, continuing without it: {e}")
    threading.Thread(target=_db_loop, daemon=True).start()