"""Slice C hardware-free source, queue, authority and timeline qualification."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import psycopg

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

    def test_conflict_then_replay_after_expiry(self):
        event = next(
            r
            for r in self.batch["records"]
            if r["lane"] == "native" and r["kind"] == "event"
        )

        def single(r):
            return self.send(dict(self.batch, records=[r]))

        single(event)
        key, digest = self.db.execute(
            "SELECT frame_key,digest FROM wsprry_history.completed"
        ).fetchone()
        self.db.execute(
            "DELETE FROM wsprry_history.evidence_origin WHERE frame_key=%s", (key,)
        )
        self.db.execute(
            "DELETE FROM wsprry_history.frame_evidence WHERE frame_key=%s", (key,)
        )
        # A freshly authorized traversal can observe the same old row at a new delivery ID.
        replay = dict(event, id="c" * 32)
        single(replay)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.frame_evidence WHERE frame_key=%s",
                (key,),
            ).fetchone(),
            (0,),
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone(),
            (0,),
        )
        self.assertTrue(
            self.db.execute(
                "SELECT expired FROM wsprry_history.frame_witness WHERE digest=%s",
                (digest,),
            ).fetchone()[0]
        )
        c = next(
            r
            for r in self.batch["records"]
            if r["lane"] == "pico"
            and r["kind"] == "event"
            and r["body"]["kind"] == "completion"
        )
        bad = copy.deepcopy(c)
        r = bad["body"]
        r.pop("completion")
        r.pop("boot_generation")
        r.update(
            kind="completion_conflict",
            coverage="unknown",
            position=r["position"].rsplit(".", 1)[0] + ".98",
        )
        bad.update(position=r["position"], id="d" * 32)
        single(bad)
        single(c)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone(),
            (0,),
        )

    def test_gap_namespace_and_return_move(self):
        self.send()
        c = next(
            r
            for r in self.batch["records"]
            if r["kind"] == "event"
            and r["lane"] == "pico"
            and r["body"]["kind"] == "completion"
        )
        g = copy.deepcopy(c)
        r = g["body"]
        r.pop("completion")
        r.update(
            kind="gap", gap={"reason": "overflow", "missing_at_receipt": [["1", "2"]]}
        )
        r["position"] = r["position"].rsplit(".", 1)[0] + ".91"
        g.update(position=r["position"], id="c" * 32)
        self.send(dict(self.batch, records=[g]))
        self.assertEqual(
            self.db.execute(
                "SELECT remaining,disputed FROM wsprry_history.pico_gap_coverage WHERE kind='gap'"
            ).fetchone(),
            (0, False),
        )
        r.pop("boot_generation")
        r.pop("gap")
        r.update(
            kind="gap_conflict",
            coverage="unknown",
            position=r["position"].rsplit(".", 1)[0] + ".92",
        )
        g.update(position=r["position"], id="d" * 32)
        self.send(dict(self.batch, records=[g]))
        self.assertTrue(
            self.db.execute(
                "SELECT disputed FROM wsprry_history.pico_gap_coverage WHERE kind='gap'"
            ).fetchone()[0]
        )
        from wsprry_history import admin
        from types import SimpleNamespace as Args

        new_pi = "9" * 32
        admin.manage(
            self.db,
            Args(
                action="enroll", pi=new_pi, label="other", evidence="fixture enrollment"
            ),
        )
        moving = Args(
            action="commission",
            pi=new_pi,
            pico=self.grant["pico"],
            assignment="5" * 32,
            epoch="2",
            evidence="verified fixture",
        )
        with self.assertRaises(psycopg.errors.UniqueViolation):
            admin.manage(self.db, moving)
        admin.manage(
            self.db,
            Args(
                action="retire",
                assignment=self.grant["assignment"],
                position=r["position"],
                evidence="fixture retirement",
            ),
        )
        admin.manage(self.db, moving)
        admin.manage(
            self.db,
            Args(
                action="retire",
                assignment=moving.assignment,
                position=r["position"],
                evidence="second retirement",
            ),
        )
        moving.pi = PI
        moving.assignment = "6" * 32
        moving.epoch = "3"
        admin.manage(self.db, moving)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.pico_grant WHERE closed IS NULL"
            ).fetchone(),
            (1,),
        )

    def test_restore_fence_and_ack_reconciliation(self):
        from types import SimpleNamespace as Args
        from wsprry_history import admin

        result = self.send()
        self.q.acknowledge(self.batch, result, 1237)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "receipt"
            path.write_text(json.dumps(self.q.receipt()))
            admin.manage(self.db, Args(action="reconcile", file=path))
            admin.manage(
                self.db, Args(action="restore-hold", evidence="fixture restore")
            )
            self.assertFalse(
                self.db.execute(
                    "SELECT enabled FROM wsprry_history.station"
                ).fetchone()[0]
            )
            self.assertTrue(
                self.db.execute(
                    "SELECT suspended FROM wsprry_history.pico_grant"
                ).fetchone()[0]
            )
            with self.assertRaises(central.Unauthorized):
                self.send()
            self.db.execute("DELETE FROM wsprry_history.delivery WHERE kind='event'")
            admin.manage(self.db, Args(action="reconcile", file=path))
            self.assertTrue(
                self.db.execute(
                    "SELECT EXISTS(SELECT FROM wsprry_history.recovery_review WHERE decision LIKE 'acknowledged data missing%')"
                ).fetchone()[0]
            )

    def test_concurrent_revocation_orders_admission(self):
        from threading import Thread, Event
        from unittest.mock import patch

        with psycopg.connect(
            os.environ["HISTORY_TEST_ADMIN_DSN"],
            dbname=self.db.info.dbname,
            autocommit=True,
        ) as writer:
            began = Event()
            done = Event()
            out = []

            def revoke():
                began.set()
                writer.execute(
                    "UPDATE wsprry_history.station_key SET retired=now() WHERE key_id=%s",
                    (KEY,),
                )
                done.set()

            original = central.validate_record

            def hold(pi, rec):
                if not began.is_set():
                    worker.start()
                    self.assertTrue(began.wait(2))
                    self.assertFalse(done.wait(0.05))
                return original(pi, rec)

            worker = Thread(target=revoke)
            with patch.object(central, "validate_record", hold):
                out.extend(self.send()["results"])
            worker.join(3)
            self.assertTrue(out and done.is_set())
            with self.assertRaises(central.Unauthorized):
                self.send()

    def test_qualified_and_undated_placement(self):
        event = next(
            r
            for r in self.batch["records"]
            if r["lane"] == "native" and r["kind"] == "event"
        )
        ev = copy.deepcopy(event)
        t = ev["body"]["terminal"]
        t["start_observed"]["realtime"] = {
            "state": "known",
            "value": {"ns": "1735689600000000000", "resolution_ns": "1000"},
        }
        t["context"]["planned_start_utc_ns"] = {
            "state": "unavailable",
            "reason": "not_captured",
        }
        self.send(dict(self.batch, records=[ev]))
        placement = lambda: self.db.execute(
            "SELECT placement FROM wsprry_history.transmission_timeline"
        ).fetchone()[0]
        self.assertEqual(placement(), "undated")
        boot = ev["position"].split(".")[2]
        self.db.execute(
            "INSERT INTO wsprry_history.clock_qualification VALUES(%s,%s,1735689600000000000,1735689600000001000,'fixture')",
            (PI, boot),
        )
        self.assertEqual(placement(), "observed start")
