import os
from datetime import datetime

import pymysql

DB_NAME = os.environ.get("MYSQL_DB", "plc_data")
CFG = dict(
    host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
    port=int(os.environ.get("MYSQL_PORT", "3306")),
    user=os.environ.get("MYSQL_USER", "root"),
    password=os.environ.get("MYSQL_PASSWORD", ""),
    charset="utf8mb4",
    connect_timeout=5,
    autocommit=True,
)


def _connect(with_db=True):
    kw = dict(CFG)
    if with_db:
        kw["database"] = DB_NAME
    return pymysql.connect(**kw)


def init():
    """Creates the database and table if they do not exist, and adds machine_id to an older table."""
    c = _connect(False)
    try:
        with c.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4")
    finally:
        c.close()
    c = _connect()
    try:
        with c.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS plc_readings (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    ts DATETIME NOT NULL,
                    machine_id INT NOT NULL DEFAULT 1,
                    model VARCHAR(40),
                    tag VARCHAR(20) NOT NULL,
                    value INT NOT NULL,
                    INDEX idx_ts (ts),
                    INDEX idx_machine_tag_ts (machine_id, tag, ts)
                )""")
            # table made by the old single-machine version: add the new column
            cur.execute(
                "SELECT COUNT(*) FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='plc_readings' AND COLUMN_NAME='machine_id'",
                (DB_NAME,))
            if cur.fetchone()[0] == 0:
                cur.execute("ALTER TABLE plc_readings ADD COLUMN machine_id INT NOT NULL DEFAULT 1 AFTER ts")
                cur.execute("ALTER TABLE plc_readings ADD INDEX idx_machine_tag_ts (machine_id, tag, ts)")
    finally:
        c.close()


def insert(machine_id, model, d, y):
    """d = {'D10': 55, ...}, y = {'Y000': True, ...}. One row per tag."""
    ts = datetime.now()
    rows = [(ts, machine_id, model, k, int(v)) for k, v in d.items()]
    rows += [(ts, machine_id, model, k, int(bool(v))) for k, v in y.items()]
    c = _connect()
    try:
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO plc_readings (ts, machine_id, model, tag, value) VALUES (%s, %s, %s, %s, %s)", rows)
    finally:
        c.close()


def history(machine_id, tag, limit=500):
    """Newest `limit` values of one tag for one machine, returned oldest first."""
    c = _connect()
    try:
        with c.cursor() as cur:
            cur.execute(
                "SELECT ts, value FROM plc_readings WHERE machine_id=%s AND tag=%s "
                "ORDER BY ts DESC LIMIT %s", (machine_id, tag, limit))
            rows = cur.fetchall()
    finally:
        c.close()
    return [{"ts": r[0].strftime("%Y-%m-%d %H:%M:%S"), "value": r[1]} for r in reversed(rows)]