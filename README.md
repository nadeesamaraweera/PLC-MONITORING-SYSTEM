# PLC Dashboard (Python + React)

## Install once
1. Python 3.10+  : https://www.python.org/downloads/  (tick "Add Python to PATH")
2. Node.js (LTS): https://nodejs.org/

## Run (Windows)
1. Double-click `1_start_backend.bat`   (leave the window open)
2. Double-click `2_start_frontend.bat`  (leave the window open)
3. Open http://localhost:5173 in Chrome or Edge

## Test without a PLC
Choose port **DEMO** and press connect.

## Add a Siemens PLC
1. Start the backend and frontend, then click **Add Siemens PLC** in the dashboard.
2. Enter the PLC name, model, IP address, TCP port, rack, slot, and data block (DB).
3. The dashboard reads ten unsigned 16-bit values from DBW0 through DBW18 and displays them as D10 through D19.
4. Siemens output controls are disabled; this integration is read-only. For S7-1200/1500, PUT/GET access may need to be enabled in TIA Portal, and optimized DBs are not supported.

Added Siemens PLC configurations are saved in `backend/machines.json`.

## Real PLC
Close Delixi Visual PLC, plug in the USB-RS485 cable, press Refresh ports, choose the COM port.
Then edit `D_MAP` and `Y_MAP` in `backend/main.py` using the Modbus address table in the PLC manual.
