"""Three modeled days in real SQLite and PostgreSQL. Requires a new database."""

import copy
import os
import tempfile
from pathlib import Path

import psycopg
from test_transmission import FENCE, KEY, PI, SECRET, inputs

from wsprry_history import central, spool, storage
from wsprry_history import handoff as wire

START = 1735689600
DAYS = 3


def profile(folder, db, picos, active):
    label = "multi" if picos else "native" if active else "idle"
    config, docs = inputs()
    terminal = next(r for r in docs["read"]["records"] if r["kind"] == "terminal")
    pico = docs["read_pico"]["pico"]["records"][1]
    queue = spool.Spool(folder / (label + ".sqlite"), PI, floor=0)
    policy = wire.digest(config)
    scope = {
        "native": "01.00000002." + "a" * 32 + "." + "b" * 16,
        "pico": "01." + "e" * 32,
    }
    count = {lane: 0 for lane in wire.LANES}
    for i in range(DAYS * 720):
        now = START + 120 * i
        for lane in wire.LANES:
            after, previous = queue.checkpoint(lane)
            start = wire.token(lane, scope[lane], count[lane])
            rows = []
            for device in range((1 if active else 0) if lane == "native" else picos):
                count[lane] += 1
                pos = wire.token(lane, scope[lane], count[lane])
                if lane == "native":
                    row = copy.deepcopy(terminal)
                    row["seq"] = str(count[lane])
                    ctx = row["terminal"]["context"]
                    ctx["key"]["run"] = str(i + 1)
                    ctx["planned_start_utc_ns"]["value"] = str(now * 10**9)
                else:
                    row = copy.deepcopy(pico)
                    row.update(
                        pico=f"{device + 1:032x}",
                        assignment=f"{device + 8:032x}",
                        sequence=str(i + 1),
                        position=pos,
                    )
                    c = row["completion"]
                    c["occurrence"] = str(i + 1)
                    c["planned_start_utc_ns"] = c["frame"]["first_planned_utc_ns"] = (
                        str(now * 10**9)
                    )
                rows.append({"position": pos, "row": row})
            end = wire.token(lane, scope[lane], count[lane])
            queue.save(
                {
                    "v": 1,
                    "pi": PI,
                    "lane": lane,
                    "start": start,
                    "after": after,
                    "next": end,
                    "head": end,
                    "policy": policy,
                    "ordinals": [count[lane]-len(rows),count[lane]-len(rows),count[lane],count[lane]],
                    "reason": "initial" if previous is None else "retained",
                    "baseline": "ready" if lane == "native" else "receipt_store",
                    "watermark": end if lane == "native" else None,
                    "coverage": {"state": "continuous", "loss_epoch": "0"}
                    if lane == "native"
                    else None,
                    "items": rows,
                },
                now,
            )
    status = queue.status()
    print(label, count, status["queued"], status["physical_bytes"], flush=True)
    if picos:
        before = db.execute(
            "SELECT pg_database_size(current_database()),pg_current_wal_insert_lsn()::text"
        ).fetchone()
        batches = sent = 0
        while (batch := queue.batch(START + DAYS * 86400))["records"]:
            ack = central.accept(db, batch, KEY + "." + SECRET, FENCE)
            assert all(r["status"] == "accepted" for r in ack["results"])
            queue.acknowledge(batch, ack, START + DAYS * 86400)
            batches += 1
            sent += len(wire.encode(batch))
        stats = db.execute(
            """SELECT (SELECT count(*) FROM wsprry_history.completed),(SELECT count(*) FROM wsprry_history.station_health),
            pg_database_size(current_database())-%s,pg_wal_lsn_diff(pg_current_wal_insert_lsn(),%s)""",
            before,
        ).fetchone()
        assert stats[0] == DAYS * 720 * (1 + picos) and queue.status()["queued"] == 0
        print(
            "recovered batches,wire bytes,frames,health rows,database growth,WAL",
            batches,
            sent,
            *stats,
            flush=True,
        )
    queue.db.close()


if __name__ == "__main__":
    with (
        psycopg.connect(os.environ["HISTORY_SAMPLE_DSN"], autocommit=True) as db,
        tempfile.TemporaryDirectory() as work,
    ):
        assert not db.execute("SELECT to_regnamespace('wsprry_history')").fetchone()[0]
        storage.initialize(db)
        db.execute(
            "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(%s,'fixture','capacity')",
            (PI,),
        )
        db.execute(
            "INSERT INTO wsprry_history.station_key(key_id,pi,digest) VALUES(%s,%s,%s)",
            (KEY, PI, central.secret_digest(SECRET)),
        )
        db.execute(
            "INSERT INTO wsprry_history.ingestion_fence VALUES(true,%s)",
            (central.secret_digest(FENCE),),
        )
        for n in range(2):
            db.execute(
                "INSERT INTO wsprry_history.pico_grant(pi,pico,assignment,epoch,commissioned) VALUES(%s,%s,%s,1,'fixture')",
                (PI, f"{n + 1:032x}", f"{n + 8:032x}"),
            )
        for picos, active in ((0, False), (0, True), (2, True)):
            profile(Path(work), db, picos, active)
