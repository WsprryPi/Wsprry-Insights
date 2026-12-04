"""Generate the Slice B capacity fixture in an empty, disposable PostgreSQL database."""

import json
import os
import re

import psycopg

from wsprry_history import reception, storage

START = 1735689600  # 2025-01-01 UTC
GRIDS = ("EM12AB", "IO91WM", "QF56", "JN58TD", "PM95", "CN87", "KG33", "GF05")


def sizes(db):
    return db.execute("""SELECT pg_database_size(current_database()),pg_current_wal_insert_lsn()::text,
        temp_bytes FROM pg_stat_database WHERE datname=current_database()""").fetchone()


def sample(db):
    if db.execute("SELECT to_regnamespace('wsprry_history') IS NOT NULL").fetchone()[0]:
        raise ValueError("use a new disposable database without the wsprry_history schema")
    storage.initialize(db)
    baseline = sizes(db)
    for band in (7, 14):
        db.execute(
            "INSERT INTO wsprry_history.call_period VALUES ('K1ABC','K1ABC',%s,%s,%s)",
            (band, START, START + 86400),
        )
        for n in range(6):
            db.execute(
                "INSERT INTO wsprry_history.receiver_period VALUES (%s,%s,%s,%s,%s,%s,'synthetic roster')",
                (
                    f"W1R{n // 2:02}",
                    f"RX{n % 2 + 1}",
                    f"fixture-{n}",
                    band,
                    START,
                    START + 86400,
                ),
            )
    for hour in range(24):
        for minute in (0, 2, 4):
            slot = START + hour * 3600 + minute * 60
            reception.plan(db, slot, slot + 120, "backfill", historical_direct=True)
    scheduled = sizes(db)
    print(
        "enrollment and checkpoints",
        scheduled[0] - baseline[0],
        "bytes",
        db.execute(
            "SELECT pg_wal_lsn_diff(%s,%s)", (scheduled[1], baseline[1])
        ).fetchone()[0],
        "WAL bytes",
    )
    for source, table in (("live", "spot_revision"), ("wd", "extended_revision")):
        before = sizes(db)

        def payload(provider, sql, remaining, deadline):
            band = int(re.search(r"WHERE band=(\d+)", sql)[1])
            slot = int(re.search(r"time>=toDateTime\((\d+)", sql)[1])
            count = 40 if provider == "live" else 6
            rows = []
            for n in range(count):
                site = n if provider == "live" else n // 2
                freq = band * 1000000 + 97102
                r = {
                    "spot_id": str(2**63 + (slot - START) * 1000 + band * 50 + site),
                    "slot": slot,
                    "band": band,
                    "rx_sign": f"W1R{site:02}",
                    "rx_loc": GRIDS[site % 8],
                    "tx_sign": "K1ABC",
                    "tx_loc": "FN31",
                    "hz": str(freq),
                    "power": 37,
                    "snr": -28 + (n + slot // 120) % 34,
                    "drift": 0,
                    "version": "fixture",
                    "code": 1,
                }
                if provider == "wd":
                    r.update(
                        receiver=f"RX{n % 2 + 1}",
                        wd_pkt_mode=2,
                        mhz=f"{freq / 1e6:.6f}2",
                        ov_count=0,
                        dt=0.2,
                        c2_noise=-143.2,
                        rms_noise=-140.5,
                        rx_status="fixture",
                        metric=50,
                    )
                rows.append(r)
            return json.dumps({"rows": len(rows), "data": rows}).encode()

        # Simulate scheduled requests without sleeping 24 hours. Preserve real
        # ticket writes and rate checks; expire fixture tickets between windows.
        while True:
            if not reception.work(db, source, "backfill", payload):
                break
            db.execute(
                "UPDATE wsprry_history.rx_request SET started_at=clock_timestamp()-interval '61 seconds'"
            )
        db.execute("SELECT pg_stat_force_next_flush()")
        after = sizes(db)
        details = db.execute(f"""SELECT count(*),sum(octet_length(body::text)),
            pg_relation_size('wsprry_history.{table}'),pg_indexes_size('wsprry_history.{table}'),
            pg_total_relation_size('wsprry_history.{table}') FROM wsprry_history.{table}""").fetchone()
        print(
            source,
            details,
            "db_growth",
            after[0] - before[0],
            "WAL",
            db.execute(
                "SELECT pg_wal_lsn_diff(%s,%s)", (after[1], before[1])
            ).fetchone()[0],
            "temp_delta",
            after[2] - before[2],
            "requests/bytes",
            db.execute(
                "SELECT sum(requests),sum(bytes_read) FROM wsprry_history.rx_scan WHERE source=%s",
                (source,),
            ).fetchone(),
        )


if __name__ == "__main__":
    with psycopg.connect(
        os.environ["HISTORY_SAMPLE_DSN"], autocommit=True
    ) as connection:
        sample(connection)
