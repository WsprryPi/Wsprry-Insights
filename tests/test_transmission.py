"""Slice C hardware-free source, queue, authority and timeline qualification."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_collector as fixtures

from wsprry_history import central, spool
from wsprry_history import handoff as wire

PI = fixtures.PI
SECRET = "c" * 64
KEY = "a" * 32
FENCE = "f" * 64


def inputs():
    native, pico = fixtures.examples()
    desc = fixtures.descriptor(native, pico)
    snap = {
        k: desc[k]
        for k in (
            "contract",
            "major",
            "stream",
            "window",
            "coverage",
            "sources",
            "pico",
        )
    }
    snap.update(kind="snapshot", state="ready", active=[])
    row = pico["pico"]["records"][1]
    config = {
        "pi": PI,
        "assignments": [{k: row[k] for k in ("pico", "assignment", "epoch")}],
    }
    return config, {
        "describe": desc,
        "snapshot": snap,
        "read": native,
        "read_pico": pico,
    }


def read(config, docs, lane, after=None, policy=None):
    return wire.read_page(
        config,
        {"v": 1, "lane": lane, "after": after, "policy": policy},
        lambda op, *_: docs[op],
    )


class Queue(unittest.TestCase):
    def setUp(self):
        dr = tempfile.TemporaryDirectory()
        self.addCleanup(dr.cleanup)
        self.path = Path(dr.name) / "queue"
        self.q = spool.Spool(self.path, PI, floor=0)
        self.addCleanup(self.q.db.close)
        self.config, self.docs = inputs()

    def test_mixed_page_policy_and_crash(self):
        rows = self.docs["read_pico"]["pico"]["records"]
        rows[0]["assignment"] = "d" * 32
        p = read(self.config, self.docs, "pico")
        self.assertIsNone(p["items"][0]["row"])
        real = self.q.put

        def fail(*a, **k):
            real(*a, **k)
            raise OSError("fixture interruption")

        with patch.object(self.q, "put", fail), self.assertRaises(OSError):
            self.q.save(p)
        self.assertEqual(self.q.checkpoint("pico"), (None, None))
        self.assertEqual(self.q.batch(10**10)["records"], [])
        self.q.save(p)
        rec = self.q.batch(10**10)["records"]
        self.assertTrue(any(r["kind"] == "excluded" for r in rec))
        self.assertFalse(any(r["body"].get("assignment") == "d" * 32 for r in rec))
        opened = spool.Spool(self.path, PI, floor=0)
        self.addCleanup(opened.db.close)
        self.assertEqual(opened.checkpoint("pico")[0], p["next"])
        with self.assertRaises(ValueError):
            opened.save(p)

    def test_baselines_policy_change_and_store_reset(self):
        for reason in ("publication_pending", "baseline_uncertain"):
            snap = self.docs["snapshot"]
            snap.pop("active", None)
            snap.update(state="retry", reason=reason)
            p = read(self.config, self.docs, "native")
            self.assertEqual(p["baseline"], reason)
            self.assertTrue(p["items"])
        self.q.save(p)
        bad = copy.deepcopy(p)
        bad["after"] = p["next"]
        bad["items"] = []
        with self.assertRaises(ValueError):
            self.q.save(bad)
        old = "01." + "b" * 32 + ".10"
        q = read(self.config, self.docs, "pico", old, wire.digest(self.config))
        self.assertEqual(q["reason"], "reset")
        policy = read(self.config, self.docs, "pico", q["next"], "1" * 64)
        self.assertEqual(policy["reason"], "policy_change")
        self.config["assignments"] = []
        q = read(self.config, self.docs, "pico")
        self.q.save(q)
        self.assertFalse(any(r["row"] for r in q["items"]))

    def test_capacity_loss_age_and_unpersistable_bookkeeping(self):
        p = read(self.config, self.docs, "native")
        self.q.ordinary = 1
        self.q.save(p, 20)
        self.assertIn("loss", [r["kind"] for r in self.q.batch(20)["records"]])
        q = read(self.config, self.docs, "pico")
        self.q.total = 1
        with self.assertRaises(OSError):
            self.q.save(q)
        self.assertEqual(self.q.checkpoint("pico"), (None, None))
        self.q.total = spool.TOTAL
        self.q.ordinary = spool.ORDINARY
        self.q.save(q, 20)
        self.q.expire(20 + spool.MAX_AGE)
        records = self.q.batch(20 + spool.MAX_AGE)["records"]
        self.assertNotIn("event", [r["kind"] for r in records])
        self.assertIn("expired", [r["body"].get("reason") for r in records])

    def test_filtered_page_and_exact_ack(self):
        self.q.save(read(self.config, self.docs, "native"), 100)
        batch = self.q.batch(104)
        ans = {
            "v": 1,
            "batch": wire.digest(batch),
            "results": [
                {"id": r["id"], "digest": wire.digest(r), "status": "accepted"}
                for r in batch["records"]
            ],
        }
        corrupt = copy.deepcopy(ans)
        corrupt["results"][-1]["id"] = "a" * 32
        with self.assertRaises(ValueError):
            self.q.acknowledge(batch, corrupt, 104)
        self.assertEqual(self.q.batch(104), batch)
        ans["results"][0]["status"] = "withheld"
        self.q.acknowledge(batch, ans, 104)
        self.assertEqual(len(self.q.batch(405)["records"]), 1)


@unittest.skipUnless(
    os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL"
)
class Transmission(unittest.TestCase):
    def setUp(self):
        fixtures.PostgreSQL.setUp(self)
        self.config, self.docs = inputs()
        self.db.execute(
            "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(%s,'fixture','synthetic')",
            (PI,),
        )
        self.db.execute(
            "INSERT INTO wsprry_history.ingestion_fence VALUES(true,%s)",
            (central.secret_digest(FENCE),),
        )
        self.db.execute(
            "INSERT INTO wsprry_history.station_key(key_id,pi,digest) VALUES(%s,%s,%s)",
            (KEY, PI, central.secret_digest(SECRET)),
        )
        self.grant = self.config["assignments"][0]
        self.db.execute(
            "INSERT INTO wsprry_history.pico_grant(pi,pico,assignment,epoch,commissioned) VALUES(%s,%s,%s,%s,'fixture')",
            (PI, *[self.grant[k] for k in ("pico", "assignment", "epoch")]),
        )
        dr = tempfile.TemporaryDirectory()
        self.addCleanup(dr.cleanup)
        self.q = spool.Spool(Path(dr.name) / "queue", PI, floor=0)
        self.addCleanup(self.q.db.close)
        for lane in wire.LANES:
            self.q.save(read(self.config, self.docs, lane), 1234)
        self.batch = self.q.batch(1236)
        self.bearer = KEY + "." + SECRET

    def send(self, batch=None, bearer=None):
        return central.accept(
            self.db, batch or self.batch, bearer or self.bearer, FENCE
        )

    def test_lost_ack_multiple_origins_and_undated(self):
        result = self.send()
        self.assertEqual(self.send(), result)
        self.assertTrue(all(r["status"] == "accepted" for r in result["results"]))
        rows = self.db.execute(
            "SELECT family,count(*) FROM wsprry_history.transmission_timeline GROUP BY 1 ORDER BY 1"
        ).fetchall()
        self.assertEqual(rows, [("pi", 2), ("pico", 5)])
        self.q.acknowledge(self.batch, result, 1237)
        self.assertEqual(self.q.status()["queued"], 0)
        # An ineligible or inoperative terminal cannot produce a lane entry.
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.transmission_timeline WHERE placement='observed start'"
            ).fetchone(),
            (0,),
        )
        self.assertGreater(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.pico_gap_coverage"
            ).fetchone()[0],
            0,
        )
        for p in json.loads(
            (
                Path(__file__).resolve().parents[1] / "grafana/transmission.json"
            ).read_text()
        )["panels"]:
            sql = (
                p["targets"][0]["rawSql"]
                .replace("${executor:sqlstring}", repr(PI))
                .replace("${frame:sqlstring}", "''")
            )
            import re

            sql = re.sub(r"\$__timeFilter\([\w.]+\)", "true", sql)
            self.db.execute(sql).fetchall()

    def test_grants_rotation_and_revocation(self):
        first = self.send()
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "key"
            replacement = central.issue(self.db, PI, out, KEY)
            other = out.read_text().strip()
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.send(bearer=other), first)
            with self.assertRaises(central.Unauthorized):
                self.send()
            self.db.execute(
                "UPDATE wsprry_history.station_key SET expires=now() WHERE key_id=%s",
                (replacement,),
            )
            with self.assertRaises(central.Unauthorized):
                self.send(bearer=other)
        self.db.execute("UPDATE wsprry_history.station SET enabled=false")
        with self.assertRaises(central.Unauthorized):
            self.send()
        with self.assertRaises(central.Unauthorized):
            central.accept(self.db, self.batch, self.bearer, "x" * 64)

    def test_assignment_move_drain_and_duplicate_probe(self):
        self.send()
        self.db.execute(
            """UPDATE wsprry_history.pico_grant SET closed=now(),drain_until=now()+interval '7 days',
                  retired_evidence='verified',incarnation=%s,last_position=9""",
            ("e" * 32,),
        )
        ack = self.send()
        for r, a in zip(self.batch["records"], ack["results"]):
            if r["kind"] == "event" and r["lane"] == "pico":
                self.assertEqual(
                    a["status"],
                    "accepted"
                    if int(r["position"].rsplit(".", 1)[1]) <= 9
                    else "withheld",
                )
        self.db.execute(
            "UPDATE wsprry_history.pico_grant SET closed=now()-interval '8 days',drain_until=now()-interval '1 day'"
        )
        result = self.send()
        self.assertIn("withheld", [r["status"] for r in result["results"]])
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone(),
            (7,),
        )

    def test_atomic_malformed_batch_and_id_content_conflict(self):
        bad = copy.deepcopy(self.batch)
        bad["records"][-1]["unknown"] = 1
        with self.assertRaises(ValueError):
            self.send(bad)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.delivery").fetchone(),
            (0,),
        )
        self.send()
        bad = copy.deepcopy(self.batch)
        bad["records"][0]["sample"] += 1
        self.assertEqual(self.send(bad)["results"][0]["status"], "withheld")
