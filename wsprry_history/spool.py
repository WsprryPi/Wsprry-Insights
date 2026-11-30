"""Crash-consistent station checkpoints and bounded SQLite outbound queue."""

import json
import secrets
import shutil
import sqlite3
import time
from collections import deque
from contextlib import ExitStack
from pathlib import Path

from . import handoff as wire
from .observation import check_coordinates

MIB = 1 << 20
ORDINARY = 448 * MIB
TOTAL = 512 * MIB
FREE_FLOOR = 1024 * MIB
MAX_AGE = 7 * 86400
# A bounded transaction touches at most one IPC page or one delivery batch.
# Leave 32 MiB for rollback-journal page images and filesystem allocation.
JOURNAL_RESERVE = 32 * MIB


class Spool:
    def __init__(self, path, pi, ordinary=ORDINARY, total=TOTAL, floor=FREE_FLOOR):
        self.path, self.pi, self.ordinary, self.total, self.floor = (
            Path(path),
            wire.identifier(pi),
            ordinary,
            total,
            floor,
        )
        self.db = sqlite3.connect(path, timeout=2, isolation_level="IMMEDIATE")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        self.db.execute("PRAGMA secure_delete=ON")
        page = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute(
            f"PRAGMA max_page_count={(total - min(JOURNAL_RESERVE, total // 16)) // page}"
        )
        with self.db:
            self.db.executescript("""CREATE TABLE IF NOT EXISTS identity(pi TEXT PRIMARY KEY);
              CREATE TABLE IF NOT EXISTS checkpoint(lane TEXT PRIMARY KEY,pos TEXT,policy TEXT,health TEXT,reported INTEGER,unknown_loss INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS queue(seq INTEGER PRIMARY KEY,id TEXT UNIQUE NOT NULL,origin TEXT NOT NULL,
                created INTEGER NOT NULL,payload BLOB NOT NULL, retry INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS delivery_status(singleton INTEGER PRIMARY KEY, last_success INTEGER,receipt BLOB);
              CREATE TABLE IF NOT EXISTS remote_backoff(singleton INTEGER PRIMARY KEY, retry_at INTEGER NOT NULL,status INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS delivery_origin(singleton INTEGER PRIMARY KEY, origin TEXT);
              CREATE TABLE IF NOT EXISTS delivery_attempt(singleton INTEGER PRIMARY KEY, revision TEXT, status TEXT);
              CREATE TABLE IF NOT EXISTS delivery_selection(singleton INTEGER PRIMARY KEY, revision TEXT);
              CREATE INDEX IF NOT EXISTS queue_origin ON queue(origin,seq);""")
            self.db.execute("BEGIN IMMEDIATE")
            if not self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='publication_cursor'").fetchone():
                # Capture is quiescent throughout the switch. Old deliveries keep their
                # original bytes and IDs until the still-compatible collector accepts them.
                self.db.execute("""CREATE TABLE publication_cursor(lane TEXT PRIMARY KEY,pos TEXT NOT NULL,
                    ordinal INTEGER NOT NULL,head TEXT NOT NULL,head_ordinal INTEGER NOT NULL)""")
                self.db.execute("CREATE TABLE cutover(singleton INTEGER PRIMARY KEY,through_seq INTEGER NOT NULL)")
                self.db.execute("INSERT INTO cutover SELECT 1,coalesce(max(seq),0) FROM queue")
            self.db.execute(
                "INSERT INTO identity SELECT ? WHERE NOT EXISTS(SELECT 1 FROM identity)",
                (pi,),
            )
            wire.check(self.db.execute("SELECT pi FROM identity").fetchall() == [(pi,)])

    def draining(self):
        return self.db.execute("SELECT EXISTS(SELECT 1 FROM queue,cutover WHERE seq<=through_seq)").fetchone()[0] == 1

    def checkpoint(self, lane):
        row = self.db.execute(
            "SELECT pos,policy FROM checkpoint WHERE lane=?", (lane,)
        ).fetchone()
        return row or (None, None)

    def usage(self):
        size = self.db.execute("PRAGMA page_size").fetchone()[0]
        pages = self.db.execute("PRAGMA page_count").fetchone()[0]
        free = self.db.execute("PRAGMA freelist_count").fetchone()[0]
        physical = self.path.stat().st_size
        try:
            physical += Path(str(self.path) + "-journal").stat().st_size
        except FileNotFoundError:
            pass  # A concurrent writer removes the rollback journal at commit.
        return (pages - free) * size, physical

    def put(self, lane, kind, pos, policy, body, now, origin=None):
        record = {
            "id": secrets.token_hex(16),
            "lane": lane,
            "kind": kind,
            "position": pos,
            "policy": policy,
            "body": body,
            "sample": now,
        }
        data = wire.encode(record)
        wire.check(len(data) < wire.BATCH_BYTES - 1024)
        self.db.execute(
            "INSERT INTO queue(id,origin,created,payload) VALUES(?,?,?,?)",
            (record["id"], origin or lane, now, data),
        )

    def save(self, reply, now=None):
        now = int(time.time()) if now is None else now
        lane = reply["lane"]
        after, old_policy = self.checkpoint(lane)
        wire.validate_page(reply, self.pi, lane, after, old_policy)
        policy = reply["policy"]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            wire.check(not self.draining() and self.checkpoint(lane) == (after, old_policy))
            used, physical = self.usage()
            room = shutil.disk_usage(self.path.parent).free
            overhead = 8 * len(wire.encode(reply)) + 64 * 1024
            ordinary = (
                used + overhead <= self.ordinary and room >= self.floor + overhead
            )
            if room < overhead or physical + overhead > self.total:
                raise OSError("spool bookkeeping capacity exhausted")
            previous, first, following, high = reply["ordinals"]
            saved = self.db.execute("SELECT pos,ordinal,head,head_ordinal FROM publication_cursor WHERE lane=?",
                                    (lane,)).fetchone()
            if saved and reply["reason"] in ("retained", "expired"):
                wire.check(saved[:2] == (after, previous))
                old = wire.position(lane, saved[2])[1]
                new = wire.position(lane, reply["head"])[1]
                wire.check(new >= old)
                points = [(old, saved[3]), (new, high), (wire.position(lane, after)[1], previous),
                          (wire.position(lane, reply["start"])[1], first)]
                for ordinal, item in enumerate(reply["items"], first + 1):
                    points.append((wire.position(lane, item["position"])[1], ordinal))
                check_coordinates(points)
            self.db.execute("INSERT OR REPLACE INTO publication_cursor VALUES(?,?,?,?,?)",
                            (lane, reply["next"], following, reply["head"], high))
            if reply["reason"] != "retained":
                self.put(
                    lane,
                    "boundary",
                    reply["start"],
                    policy,
                    {"previous": after, "reason": reply["reason"]},
                    now,
                )
            scope, start = wire.position(lane, reply["start"])
            if reply["reason"] in ("initial", "expired") and first > previous:
                self.put(lane, "loss", reply["start"], policy,
                         {"reason": "source_window", "first_ordinal": previous + 1,
                          "last_ordinal": first, "publications": first - previous}, now)
            if reply["items"] and not ordinary:
                self.put(
                    lane,
                    "loss",
                    reply["next"],
                    policy,
                    {"first": reply["items"][0]["position"], "reason": "capacity"},
                    now,
                )
            else:
                first = None
                for item in reply["items"]:
                    pos, row = item["position"], item["row"]
                    if row is None:
                        first = first or pos
                        last = pos
                        continue
                    if first:
                        self.put(lane, "excluded", last, policy, {"first": first}, now)
                        first = None
                    self.put(
                        lane, "event", pos, policy, row, now, row.get("pico", lane)
                    )
                if first:
                    self.put(lane, "excluded", last, policy, {"first": first}, now)
            prior = self.db.execute(
                "SELECT health,reported,unknown_loss FROM checkpoint WHERE lane=?",
                (lane,),
            ).fetchone()
            coverage = reply["coverage"] or {}
            sticky = bool(
                (prior and prior[2])
                or reply["reason"] in ("reset", "expired", "policy_change")
                or coverage.get("range") == "unknown"
                or (reply["items"] and not ordinary)
            )
            health = {
                "unknown_loss": sticky,
                "state": "reachable",
                "baseline": reply["baseline"],
                "coverage": reply["coverage"],
                "head": reply["head"],
                "watermark": reply["watermark"],
            }
            signature = wire.encode(
                [health["state"], health["baseline"], health["coverage"], sticky]
            )
            prev = prior
            if (
                not prev
                or prev[0] != signature
                or now - prev[1] >= 300
                or reply["reason"] != "retained"
            ):
                health["backlog"] = self.db.execute(
                    "SELECT count(*) FROM queue"
                ).fetchone()[0]
                self.put(lane, "health", reply["next"], policy, health, now)
                report = now
            else:
                report = prev[1]
                if not reply["items"]:
                    return
            self.db.execute(
                "INSERT OR REPLACE INTO checkpoint VALUES(?,?,?,?,?,?)",
                (lane, reply["next"], policy, signature, report, int(sticky)),
            )

    def unavailable(self, lane, now):
        with self.db:
            if self.draining():
                return
            pos, policy = self.checkpoint(lane)
            record = self.db.execute(
                "SELECT health,reported,unknown_loss FROM checkpoint WHERE lane=?",
                (lane,),
            ).fetchone()
            if record and record[0] == "unavailable" and now - record[1] < 300:
                return
            self.put(
                lane,
                "health",
                pos,
                policy,
                {
                    "state": "unavailable",
                    "unknown_loss": bool(record and record[2]),
                    "baseline": None,
                    "coverage": None,
                    "head": None,
                    "watermark": None,
                    "backlog": self.db.execute("SELECT count(*) FROM queue").fetchone()[
                        0
                    ],
                },
                now,
            )
            self.db.execute(
                "INSERT OR REPLACE INTO checkpoint VALUES(?,?,?,?,?,?)",
                (
                    lane,
                    pos,
                    policy,
                    "unavailable",
                    now,
                    int(bool(record and record[2])),
                ),
            )

    def expire(self, now):
        # Replace a bounded set of expired evidence with explicit range markers in
        # the same transaction. Keep loss/boundary witnesses until delivery.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.draining():
                return 0
            rows = self.db.execute(
                "SELECT seq,payload FROM queue WHERE created<=? AND json_extract(CAST(payload AS TEXT),'$.position') IS NOT NULL AND json_extract(CAST(payload AS TEXT),'$.kind') IN ('event','excluded','health') ORDER BY seq LIMIT 64",
                (now - MAX_AGE,),
            ).fetchall()
            for seq, data in rows:
                rec = json.loads(data)
                if rec["position"]:
                    self.put(
                        rec["lane"],
                        "loss",
                        rec["position"],
                        rec["policy"],
                        {
                            "first": rec["body"].get("first", rec["position"]),
                            "reason": "expired",
                        },
                        now,
                    )
                self.db.execute("DELETE FROM queue WHERE seq=?", (seq,))
            return len(rows)

    def batch(self, now):
        # Select origin heads using the small covering index. Sorting whole
        # observation bodies would spill an outage-sized queue to temporary disk.
        heads = self.db.execute(
            """SELECT q.origin FROM queue q JOIN (
            SELECT origin,min(seq) AS seq FROM queue GROUP BY origin) h USING(origin,seq)
            WHERE q.retry<=? ORDER BY seq LIMIT 256""",
            (now,),
        ).fetchall()
        records = []
        self.batch_limited = False
        size = len(wire.encode({"v": 1, "pi": self.pi, "records": []}))
        with ExitStack() as opened:
            pending = deque()
            for (origin,) in heads:
                cursor = self.db.execute(
                    "SELECT retry,payload FROM queue WHERE origin=? ORDER BY seq LIMIT 256",
                    (origin,),
                )
                opened.callback(cursor.close)
                pending.append(cursor)
            while pending and len(records) < wire.MAX_ITEMS:
                cursor = pending.popleft()
                row = cursor.fetchone()
                if row is None or row[0] > now:
                    continue
                payload = row[1]
                size += len(payload) + bool(records)
                if size > wire.BATCH_BYTES:
                    self.batch_limited = True
                    break
                records.append(json.loads(payload))
                pending.append(cursor)
        return {"v": 1, "pi": self.pi, "records": records}

    def select_destination(self, revision):
        row = self.db.execute("SELECT revision FROM delivery_selection WHERE singleton=1").fetchone()
        if row == (revision,) or (row is None and revision is None):
            return
        with self.db:
            self.db.execute("DELETE FROM remote_backoff")
            self.db.execute("UPDATE queue SET retry=0 WHERE retry!=0")
            self.db.execute("INSERT OR REPLACE INTO delivery_selection VALUES(1,?)", (revision,))

    def acknowledge(self, batch, response, now, origin=None, revision=None):
        wire.fields(response, "v batch results")
        wire.check(
            type(response["v"]) is int
            and response["v"] == 1
            and response["batch"] == wire.digest(batch)
        )
        rows = response["results"]
        wire.check(isinstance(rows, list) and len(rows) == len(batch["records"]))
        with self.db:
            for rec, result in zip(batch["records"], rows):
                wire.fields(result, "id digest status")
                wire.check(
                    result["id"] == rec["id"]
                    and result["digest"] == wire.digest(rec)
                    and result["status"] in ("accepted", "withheld")
                )
                if result["status"] == "accepted":
                    self.db.execute(
                        "DELETE FROM queue WHERE id=? AND payload=?",
                        (rec["id"], wire.encode(rec)),
                    )
                else:
                    self.db.execute(
                        "UPDATE queue SET retry=? WHERE id=?", (now + 300, rec["id"])
                    )

            self.db.execute("UPDATE cutover SET through_seq=0 WHERE through_seq>0 AND NOT EXISTS"
                            "(SELECT 1 FROM queue WHERE seq<=cutover.through_seq)")
            accepted = [r for r in rows if r["status"] == "accepted"]
            self.db.execute("INSERT OR REPLACE INTO delivery_attempt VALUES(1,?,?)",
                            (revision, "accepted" if len(accepted) == len(rows) else "withheld"))
            if accepted:
                self.db.execute("INSERT OR REPLACE INTO delivery_origin VALUES(1,?)", (origin,))
                self.db.execute("DELETE FROM remote_backoff")
                receipt = {
                    "pi": self.pi,
                    "batch": response["batch"],
                    "accepted": accepted,
                }
                self.db.execute(
                    "INSERT OR REPLACE INTO delivery_status VALUES(1,?,?)",
                    (now, wire.encode(receipt)),
                )

    def receipt(self):
        row = self.db.execute(
            "SELECT receipt FROM delivery_status WHERE singleton=1"
        ).fetchone()
        return json.loads(row[0]) if row else None

    def defer(self, until, status):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO remote_backoff VALUES(1,?,?)", (until, status)
            )

    def remote_backoff(self):
        return self.db.execute(
            "SELECT retry_at,status FROM remote_backoff WHERE singleton=1"
        ).fetchone()

    def status(self):
        used, physical = self.usage()
        percent = 100 * physical / self.total
        return {
            "remote_backoff": self.remote_backoff(),
            "queued": self.db.execute("SELECT count(*) FROM queue").fetchone()[0],
            "used_bytes": used,
            "physical_bytes": physical,
            "capacity_percent": round(percent, 2),
            "ordinary_pressure": used >= self.ordinary,
            "capacity": "critical"
            if percent >= 90
            else "warning"
            if percent >= 75
            else "normal",
            "last_delivery": self.db.execute(
                "SELECT max(last_success) FROM delivery_status"
            ).fetchone()[0],
            "checkpoints": dict(self.db.execute("SELECT lane,pos FROM checkpoint")),
        }
