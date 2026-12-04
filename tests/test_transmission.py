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
    snap.update(kind="snapshot", state="ready", process_boot=native["records"][0]["process_boot"], active=[])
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

    def test_inconsistent_publication_ordinals_do_not_advance_queue(self):
        # Even a locally valid page cannot change the ordinal of an already
        # observed head. Sparse cursors make both counts individually plausible.
        from wsprry_history import observation
        scope = "01." + "e"*32
        original = {"pi":PI,"origin":scope+".1","head":scope+".9",
                    "floor_ordinal":"1","head_ordinal":"4","state":"available"}
        changed = dict(original,head_ordinal="5")
        with self.assertRaises(ValueError):
            observation.check_progress(observation.window_sample(original,PI,False),
                                       observation.window_sample(changed,PI,False))
        with self.assertRaises(ValueError):
            observation.check_progress(observation.window_sample(original,PI,False),
                                       observation.window_sample(dict(original,origin=scope+".0",floor_ordinal="0"),PI,False))
        # The old descriptor identified position 9 as ordinal 4. The next page
        # moves its head forward but places ordinal 3 at that same position.
        page = dict(original, state="ready", head=scope+".15", head_ordinal="7",
                    after=scope+".2", after_ordinal="2", next=scope+".9", next_ordinal="3",
                    records=[{"position":scope+".9"}])
        with self.assertRaises(ValueError):
            observation.check_progress(observation.window_sample(original,PI,False),
                                       observation.window_sample(page,PI,False))
        self.assertEqual(self.q.checkpoint("pico"), (None,None))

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

    def test_batch_bounds_and_fair_origin_order(self):
        for size in (2, 2048):
            with self.q.db:
                self.q.db.execute("DELETE FROM queue")
                for i in range(310):
                    self.q.put(
                        "native",
                        "health",
                        None,
                        None,
                        {"n": i, "payload": "x" * size},
                        10,
                        origin=str(i % 2),
                    )
            b = self.q.batch(15)
            self.assertLessEqual(len(wire.encode(b)), wire.BATCH_BYTES)
            self.assertEqual(self.q.batch_limited, size > 2)
            self.assertEqual(
                [r["body"]["n"] for r in b["records"]], list(range(len(b["records"])))
            )
            if size == 2:
                self.assertEqual(len(b["records"]), 256)
            else:
                self.assertLess(len(b["records"]), 256)
                next_row = self.q.db.execute(
                    "SELECT payload FROM queue ORDER BY seq LIMIT 1 OFFSET ?",
                    (len(b["records"]),),
                ).fetchone()[0]
                self.assertGreater(
                    len(wire.encode(b)) + 1 + len(next_row), wire.BATCH_BYTES
                )

    def test_remote_backoff_survives_restart(self):
        self.q.defer(1000, 429)
        reopened = spool.Spool(self.path, PI, floor=0)
        self.addCleanup(reopened.db.close)
        self.assertEqual(reopened.status()["remote_backoff"], (1000, 429))

    def test_ipc_original_bytes_and_trailing_data(self):
        import socket
        import struct
        import time

        limit = 8192
        for delta in (0, 1):
            doc = {
                "field": "é"
                + "x" * (limit - 4 - len(wire.encode({"field": "é"})) + delta)
            }
            a, b = socket.socketpair()
            with a, b:
                deadline = time.monotonic() + 2
                if delta:
                    with self.assertRaises(ValueError):
                        wire.send(a, doc, limit, deadline)
                else:
                    wire.send(a, doc, limit, deadline)
                    self.assertEqual(wire.framed(b, limit, deadline), doc)
        for payload, declared, extra in (
            (b"{}", 2, b"x"),
            (b"{}", 3, b""),
            (b"{}", limit, b""),
            (b'{"v":1,"v":2}', 13, b""),
        ):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                a.sendall(struct.pack("!I", declared) + payload + extra)
                a.shutdown(socket.SHUT_WR)
                wire.framed(b, limit, time.monotonic() + 1)

    def test_floor_reserve_and_warning_indicators(self):
        from types import SimpleNamespace

        native = read(self.config, self.docs, "native")
        with patch(
            "wsprry_history.spool.shutil.disk_usage",
            return_value=SimpleNamespace(free=spool.FREE_FLOOR),
        ):
            self.q.floor = spool.FREE_FLOOR
            self.q.save(native, 100)
        kinds = {r["kind"] for r in self.q.batch(100)["records"]}
        self.assertIn("loss", kinds)
        self.assertNotIn("event", kinds)
        for pct, state in ((74, "normal"), (75, "warning"), (90, "critical")):
            with patch.object(
                self.q, "usage", return_value=(100, self.q.total * pct / 100)
            ):
                self.assertEqual(self.q.status()["capacity"], state)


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

    def test_i2c_pattern_survives_station_queue_and_central_replay(self):
        rows = self.docs["read_pico"]["pico"]["records"]
        frame = rows[1]["completion"]["frame"]
        for invalid in ({"i2c_pattern": -1}, {"i2c_pattern": 256}, {"i2c_pattern": True},
                        {"i2c_pattern": 0, "filter_id": 1}):
            frame["selector"] = {"state": "selected", **invalid}
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                read(self.config, self.docs, "pico")

        frame["selector"] = {"state": "selected", "i2c_pattern": 0}
        station = spool.Spool(self.q.path.parent / "i2c", PI, floor=0)
        self.addCleanup(station.db.close)
        station.save(read(self.config, self.docs, "pico"), 1234)
        batch = station.batch(1236)
        ack = self.send(batch)
        self.assertTrue(all(r["status"] == "accepted" for r in ack["results"]))
        self.assertEqual(self.send(batch), ack)
        selectors = self.db.execute(
            "SELECT selector FROM wsprry_history.transmission_timeline WHERE family='pico'"
        ).fetchall()
        self.assertEqual(selectors.count((frame["selector"],)), 1)
        station.acknowledge(batch, ack, 1237)
        self.assertEqual(station.status()["queued"], 0)

    def test_source_window_checkpoint_rollback_restart_and_collector(self):
        import sqlite3
        from wsprry_history import observation, storage

        lane = "pico"
        original = self.docs["read_pico"]["pico"]
        scope = original["head"].rsplit(".",1)[0]
        token = lambda n: f"{scope}.{n}"
        policy = wire.digest(self.config)
        # An existing checkpoint can predate the producer's ordinal metadata.
        with self.q.db:
            self.q.db.execute("DELETE FROM publication_cursor WHERE lane=?", (lane,))
            self.q.db.execute("UPDATE checkpoint SET pos=?,policy=? WHERE lane=?", (token(100),policy,lane))
        def expiry(previous, floor, head):
            window = dict(pi=PI, origin=token(floor), head=token(head), floor_ordinal=str(floor),
                          head_ordinal=str(head))
            self.docs["describe"]["pico"].update(window)
            self.docs["read_pico"]["pico"] = dict(window,state="expired",after=token(previous),
                                                   after_ordinal=str(previous))
            return read(self.config,self.docs,lane,*self.q.checkpoint(lane))

        first = expiry(100,140,141)
        self.q.db.execute("CREATE TRIGGER fail_resume BEFORE INSERT ON checkpoint BEGIN SELECT RAISE(ABORT,'fixture'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.q.save(first,1240)
        self.assertEqual(self.q.checkpoint(lane),(token(100),policy))
        self.assertFalse(any(r["body"].get("reason") == "source_window" for r in self.q.batch(1240)["records"]))
        self.q.db.execute("DROP TRIGGER fail_resume")
        self.q.save(first,1240)
        with self.assertRaises(ValueError):
            self.q.save(first,1240)
        again = spool.Spool(self.q.path,PI,floor=0)
        self.addCleanup(again.db.close)
        self.assertEqual(again.checkpoint(lane),(token(140),policy))
        capture = copy.deepcopy(self.docs["read_pico"])
        storage.ingest(self.db,PI,[capture,capture])
        self.assertEqual(self.db.execute("SELECT count(*) FROM wsprry_history.observation_notice WHERE evidence->>'reason'='source_window'").fetchone()[0],1)
        # Retry a committed delivery after a restart and a lost central reply.
        batch = again.batch(1241)
        ack = self.send(batch)
        self.assertEqual(self.send(batch),ack)
        again.acknowledge(batch,ack,1241)
        # The durable head already bound position 141 to ordinal 141. A later
        # floor at 146 cannot claim that same ordinal, even with a higher head.
        inconsistent = dict(first, after=token(140), start=token(146), next=token(146),
                            head=token(160), ordinals=[140,141,141,150])
        with self.assertRaises(ValueError):
            self.q.save(inconsistent,1242)
        self.assertEqual(self.q.checkpoint(lane),(token(140),policy))
        self.assertEqual(self.q.db.execute("SELECT head,head_ordinal FROM publication_cursor WHERE lane=?",
                                           (lane,)).fetchone(),(token(141),141))
        next_gap = expiry(140,150,151)
        self.q.save(next_gap,1242)
        row = copy.deepcopy(original["records"][1])
        row["position"] = token(151)
        window = {k:v for k,v in self.docs["describe"]["pico"].items()
                  if k in ("pi","origin","head","floor_ordinal","head_ordinal")}
        self.docs["read_pico"]["pico"] = dict(window,state="ready",after=token(150),after_ordinal="150",
                                              next=token(151),next_ordinal="151",records=[row])
        self.q.save(read(self.config,self.docs,lane,*self.q.checkpoint(lane)),1243)
        batch = self.q.batch(1244)
        self.assertEqual(self.send(batch),self.send(batch))
        losses = self.db.execute("""SELECT h.detail FROM wsprry_history.station_health h
            JOIN wsprry_history.delivery d USING(pi,id) WHERE d.kind='loss' AND h.detail->>'reason'='source_window'
            ORDER BY (h.detail->>'first_ordinal')::bigint""").fetchall()
        self.assertEqual([(r["first_ordinal"],r["last_ordinal"],r["publications"]) for (r,) in losses],
                         [(101,140,40),(141,150,10)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM wsprry_history.publication_binding WHERE position=%s",
                                         (token(151),)).fetchone()[0],1)
        report = self.db.execute("""SELECT first_ordinal,last_ordinal,missing_publications,missed_transmissions
            FROM wsprry_history.publication_gaps WHERE pi=%s ORDER BY first_ordinal""",(PI,)).fetchall()
        self.assertEqual(report, [(101,140,40,None),(141,150,10,None)])
        for field,value in (("pi","0"*32),("after_ordinal","151"),("head_ordinal","0"),("next_ordinal","152")):
            bad = copy.deepcopy(self.docs["read_pico"])
            bad["pico"][field] = value
            with self.assertRaises(ValueError):
                observation.check_page(bad,PI,token(150))

    def test_replay_two_boots_with_reused_run_on_one_page(self):
        from wsprry_history import observation, storage

        native = copy.deepcopy(self.docs["read"])
        sample = next(row for row in native["records"] if row["kind"] == "terminal")
        start = native["window"]["oldest_start"]
        scope = wire.position("native",start)[0]
        native["records"] = []
        for seq, boot in ((1,"a"*32),(2,"b"*32)):
            row = copy.deepcopy(sample)
            row.update(seq=str(seq),process_boot=boot)
            native["records"].append(row)
        native["next"] = native["window"]["head"] = wire.token("native",scope,2)
        native["more"] = False
        self.assertEqual(observation.check_page(native,PI,start),native["next"])
        self.docs["read"] = native
        for doc in (self.docs["describe"],self.docs["snapshot"]):
            doc["window"] = native["window"]
        self.docs["snapshot"]["process_boot"] = "b"*32
        isolated = spool.Spool(self.q.path.parent/"two-boots",PI,floor=0)
        self.addCleanup(isolated.db.close)
        isolated.save(read(self.config,self.docs,"native"),1300)
        batch = isolated.batch(1301)
        self.assertEqual(self.send(batch),self.send(batch))
        storage.ingest(self.db,PI,[native,native])
        self.assertEqual(self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone()[0],2)

    def test_trusted_capture_scope_change_uses_unknown_coverage(self):
        from wsprry_history import observation, storage

        native = self.docs["read"]
        pico = self.docs["read_pico"]
        native_prev = native["window"]["head"].replace(".00000002.",".00000001.",1)
        pico_prev = "01." + "0"*32 + ".233"
        reset_native = {key:native[key] for key in ("contract","major","stream","window","coverage")}
        reset_native.update(kind="resync",reason="policy_changed",after=native_prev)
        reset_pico = {key:pico[key] for key in ("contract","major","kind")}
        window = self.docs["describe"]["pico"]
        reset_pico["pico"] = {key:window[key] for key in ("pi","origin","head","floor_ordinal","head_ordinal")}
        reset_pico["pico"].update(state="resync",reason="stream_changed",after=pico_prev)

        def exchange(op, pos=None):
            if pos == native_prev:
                return reset_native
            if pos == pico_prev:
                return reset_pico
            return self.docs[op]

        pages = list(observation.capture(PI,native_prev,pico_prev,exchange))
        storage.ingest(self.db,PI,pages)
        storage.ingest(self.db,PI,pages)
        changes = self.db.execute("""SELECT evidence FROM wsprry_history.observation_notice
                                    WHERE evidence->>'reason'='reset'""").fetchall()
        self.assertEqual({row["previous"] for (row,) in changes},{native_prev,pico_prev})
        self.assertTrue(all("publications" not in row for (row,) in changes))
        forged = copy.deepcopy(reset_pico)
        forged["pico"]["after"] = window["origin"]
        with self.assertRaises(ValueError):
            storage.ingest(self.db,PI,[forged])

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

    def test_applied_rf_periods_through_station_and_central(self):
        from wsprry_history import association, feed, storage

        source = Path(os.environ.get("HISTORY_PI_SOURCE", fixtures.ROOT.parent / "WsprryPi"))
        examples = json.loads((source / "docs/development/history-observation/correction-examples.json").read_bytes())
        base = 1796145720  # First pilot cycle, with unrelated synthetic identities and digests.
        native = self.docs["read"]
        records = []
        for i, template in enumerate([0, 0, 1, 1, 0, 2, 2, 2]):
            row = copy.deepcopy(examples["read"][template])
            row.update(seq=str(i+1), process_boot=("a" if i < 4 else "b") * 32)
            ctx = row["terminal"]["context"]
            ctx.update(executor_id=PI, key={"run": str(i+1), "frame": 1})
            ctx["planned_start_utc_ns"]["value"] = str((base+120*i+1)*10**9)
            gpio = ctx["correction"]["value"]["committed_gpio"]["value"]
            if i == 0:
                gpio["mode"] = "stale_estimate_plus_residual"
                ctx["correction"]["value"]["input_ppm"] += 0.125
                for field in ("selected_component_ppm", "additional_ppm", "effective_ppm"):
                    gpio[field] += 0.125
            if i == 1:
                gpio["reference_observed_utc_s"] = {"state":"known","value":str(base)}
            if i == 6:
                gpio.pop("source")
            records.append(row)
        # Interleave the same transmitter at another planned frequency in this
        # band and in another band. Source comparisons stay with each carrier.
        for i, center in enumerate((14097000, 7038600), start=len(records)+1):
            extra = copy.deepcopy(records[-1])
            extra["seq"] = str(i)
            ctx = extra["terminal"]["context"]
            ctx["key"]["run"] = str(i)
            ctx["planned_start_utc_ns"]["value"] = str((base+6*120+1)*10**9)
            ctx["frequency"]["value"]["nhz"] = str(center*10**9)
            ctx["wspr"]["value"]["nominal_dial_nhz"]["value"] = str((center-1500)*10**9)
            records.append(extra)
        native["records"] = records
        head = native["next"].rsplit(".", 1)[0] + f".{len(records):016x}"
        native["next"] = head
        for doc in (native, self.docs["describe"], self.docs["snapshot"]):
            doc["window"]["head"] = head
        part = self.docs["read_pico"]["pico"]
        grant = self.grant
        rows = []
        for i, (source_name, manual, effective) in enumerate((
            ("manual", -125, -125), ("pps", 0, 20000), ("pps", 0, 20015), ("pps", 250, 265), (None, None, None)
        )):
            row = copy.deepcopy(examples["read_pico"][0 if source_name else 1])
            row.update(pi=PI, **grant, position=part["origin"][:-1]+str(i+1), sequence=str(i+1))
            completion = row["completion"]
            completion["occurrence"] = str(i+1)
            when = str((base+120*i+1)*10**9)
            completion["planned_start_utc_ns"] = completion["frame"]["first_planned_utc_ns"] = when
            # Same planned RF frequency and band as the native transmitter.
            completion["frame"].update(dial_hz=14095600, nominal_center_nhz="14097100000000000")
            if source_name:
                completion["frame"]["rf_correction"].update(source=source_name, manual_ppb=manual, effective_ppb=effective)
            rows.append(row)
        part.update(records=rows, next=rows[-1]["position"], head=rows[-1]["position"])
        fixtures.receipt_page(part)
        self.docs["describe"]["pico"].update(head=part["head"], head_ordinal=part["head_ordinal"])
        station = spool.Spool(self.q.path.parent / "periods", PI, floor=0)
        self.addCleanup(station.db.close)
        for lane in wire.LANES:
            station.save(read(self.config, self.docs, lane), 1234)
        batch = station.batch(1236)
        invalid = copy.deepcopy(self.docs)
        invalid["read_pico"]["pico"]["records"][0]["completion"]["frame"]["rf_correction"]["effective_ppb"] += 1
        checkpoint = station.checkpoint("pico")
        with self.assertRaisesRegex(ValueError, "inconsistent manual"):
            station.save(read(self.config, invalid, "pico"), 1235)
        self.assertEqual(checkpoint, station.checkpoint("pico"))
        bad_batch = copy.deepcopy(batch)
        bad_event = next(r for r in bad_batch["records"] if r["lane"]=="pico" and r["kind"]=="event" and r["body"]["sequence"]=="1")
        bad_event["body"]["completion"]["frame"]["rf_correction"]["effective_ppb"] += 1
        with self.assertRaisesRegex(ValueError, "inconsistent manual"):
            self.send(bad_batch)
        self.assertEqual(self.db.execute("SELECT count(*) FROM wsprry_history.delivery").fetchone(), (0,))
        ack = self.send(batch)
        self.assertTrue(all(r["status"] == "accepted" for r in ack["results"]))
        self.assertEqual(self.send(batch), ack)
        station.acknowledge(batch, ack, 1237)
        # Only one receiver returns across the first two native periods.
        for i, offset in enumerate((-20,-20,5,5,70)):
            slot = base+i*120
            reports = []
            for j, receiver in enumerate(("W1AAA", "W2BBB" if i<2 else "W3CCC")):
                raw = fixtures.raw_spot(10*i+j, "AA0NT", "EM18")
                raw.update(slot=slot, band=14, rx_sign=receiver, hz=str(14097100+offset))
                reports.append(feed.parse_row(raw, slot, 14))
            storage.refresh(self.db, slot, 14, lambda *_: reports)
        self.db.execute("INSERT INTO wsprry_history.call_period VALUES ('AA0NT','AA0NT',14,%s,%s)", (base, base+120*8))
        association.reconcile(self.db, 100)
        executors = "'pi."+PI+"','pico."+grant["pico"]+"'"
        def dashboard_rows(file, title, *, first=base, until=base+120*8, frame="", baseline=""):
            panels = json.loads((fixtures.ROOT/"grafana"/file).read_bytes())["panels"]
            query = next(p for p in panels if p["title"] == title)["targets"][0]["rawSql"]
            query = query.replace("${executor:sqlstring}", executors).replace("${source:sqlstring}", "'both'")
            query = query.replace("${frame:sqlstring}", "'"+frame+"'").replace("${baseline:sqlstring}", "'"+baseline+"'")
            query = query.replace("$__timeFilter(f.event_time)", f"f.event_time >= to_timestamp({first}) AND f.event_time < to_timestamp({until})")
            with self.db.cursor(row_factory=psycopg.rows.dict_row) as cur:
                return cur.execute(query).fetchall()

        def periods(first=base, until=base+120*8):
            results = [dashboard_rows(file, "Frequency recommendation by period", first=first, until=until)
                       for file in ("adjustments.json","transmission.json")]
            self.assertEqual(*results)
            return results[0]

        result = periods()
        native_periods = [r for r in result if r["Transmitter"] == "pi."+PI]
        pi = [r for r in native_periods if r["Planned Hz"] == 14097100]
        other = [(r["Band"],r["Planned Hz"],r["Period begins"]) for r in native_periods if r not in pi]
        self.assertCountEqual(other, [(14,14097000,"Start of selection"),(7,7038600,"Start of selection")])
        pilot = json.loads((fixtures.ROOT/"engineering/development/phase-3b-clock-reference-panel.json").read_bytes())
        field_sql = pilot["targets"][0]["rawSql"].replace("$__timeFilter(f.event_time)", "true")
        self.assertEqual(self.db.execute(field_sql.replace("${executor:sqlstring}", executors)).fetchall(), [])
        self.assertEqual([r["Completed frames"] for r in pi], [2,2,1,1,1,1])
        self.assertEqual(pi[1]["Period begins"], "Recorded RF source: Host-clock estimate → Direct RP1 PPS")
        self.assertEqual(pi[2]["Period begins"], "New execution boot · Recorded RF source: Direct RP1 PPS → Host-clock estimate")
        self.assertEqual(pi[4]["Applied RF source"], "unrecorded")
        self.assertEqual(pi[1]["Reporting callsigns shared with prior period"], 1)
        self.assertEqual(pi[1]["Median improvement vs prior (Hz)"], 15)
        pico = [r for r in result if r["Transmitter"].startswith("pico.")]
        self.assertEqual([r["Completed frames"] for r in pico], [1,2,1,1])
        self.assertIn("Manual → PPS-derived", pico[1]["Period begins"])
        self.assertIn("Manual correction -0.125 ppm → Residual trim 0 ppm", pico[1]["Period begins"])
        self.assertEqual(pico[2]["Period begins"], "Residual trim 0 ppm → Residual trim 0.25 ppm")
        self.assertEqual(pico[-1]["Applied RF source"], "unrecorded")
        middle = [r for r in periods(base+120, base+3*120) if r["Transmitter"]=="pi."+PI]
        self.assertEqual([(r["Period begins"],r["Completed frames"]) for r in middle],
                         [("Start of selection",1),(pi[1]["Period begins"],1)])
        last, = periods(base+7*120)
        self.assertEqual((last["Period begins"],last["Completed frames"]), ("Start of selection",1))
        from wsprry_history.storage import canonical
        import hashlib
        def frame_id(run):
            key = ["pi", PI, "a"*32, str(run), 1]
            return hashlib.sha256(canonical(key).encode()).hexdigest()
        selected = dict(frame=frame_id(3), baseline=frame_id(1))
        agreement, = dashboard_rows("combined.json","Reporting callsign agreement for selected frame", **selected)
        self.assertEqual((agreement["Reporting callsigns"],agreement["High"],agreement["Median Hz"]), (2,2,5))
        comparison, = dashboard_rows("combined.json","Did the change help?", **selected)
        self.assertEqual((comparison["Paired reporting callsigns"],comparison["Median improvement (Hz)"],comparison["Median shift (Hz)"]), (1,15,25))

    def test_period_feedback_keeps_manual_changes_and_returning_reporters_separate(self):
        dashboard = json.loads((Path(__file__).resolve().parents[1] / "grafana/transmission.json").read_text())
        query = next(p for p in dashboard["panels"] if p["id"] == 8)["targets"][0]["rawSql"]
        adjustments = json.loads((Path(__file__).resolve().parents[1] / "grafana/adjustments.json").read_text())
        self.assertEqual(adjustments["panels"][0]["targets"][0]["rawSql"], query)
        # Supply frame-bound input rows directly. The adjacent test exercises the real views.
        frames = """WITH frames AS (
          SELECT 'pi.test' AS executor_key,'boot' AS boot,i::text AS frame_id,120*i AS cycle,
            14 AS band,14097100000000000::numeric AS nominal_nhz,'gpio' AS backend,'rp1' AS profile,
            jsonb_build_object('mode','fixed_manual','selected_component_ppm',CASE WHEN i BETWEEN 5 AND 8 THEN 1 ELSE 0 END) AS gpio,
            NULL::jsonb AS pico_rf,NULL::text AS epoch,NULL::text AS reference_mode,NULL::int AS manual_ppb FROM generate_series(1,12) i
        ), mock_candidates AS (
          SELECT i::text AS frame_id,i*120 AS slot,14 AS band,
            jsonb_build_object('receiver','A','source','live','independent_key',i) AS report,
            jsonb_build_object('key',i,'residual_nhz',1000000000::bigint *
              CASE WHEN i<=4 THEN -20 WHEN i<=10 THEN 0 ELSE 15 END) AS candidate
          FROM generate_series(1,12) i
        ), settings AS ("""
        query = frames + query.split("), settings AS (", 1)[1]
        query = query.replace("wsprry_history.linked_candidate", "mock_candidates")
        with self.db.cursor(row_factory=psycopg.rows.dict_row) as cur:
            first, second, third = cur.execute(query).fetchall()
        self.assertEqual(first["Recommendation"], "Try shifting RF 20 Hz higher")
        self.assertEqual(first["Later cycles closer"], 2)
        self.assertEqual(second["Period begins"], "Manual correction 0 ppm → Manual correction 1 ppm")
        self.assertEqual(second["Recommendation"], "Keep RF target unchanged")
        self.assertEqual(second["Median improvement vs prior (Hz)"], 20)
        self.assertEqual(third["Completed frames"], 4)
        self.assertEqual(third["Recommendation"], "Later reports shifted — review a newer period")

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

    def test_rotation_boundaries_and_suspect_interval(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from types import SimpleNamespace as Args

        from wsprry_history import admin

        self.send()

        def check_status(days, remaining, expected):
            self.db.execute(
                "UPDATE wsprry_history.station_key SET issued=now()-%s*interval '1 day',expires=now()+%s*interval '1 day'",
                (days, remaining),
            )
            output = StringIO()
            with redirect_stdout(output):
                admin.manage(self.db, Args(action="key-status", pi=PI))
            self.assertIn(expected, output.getvalue())
            self.assertNotIn(SECRET, output.getvalue())

        check_status(60, 30, "rotation due")
        check_status(77, 13, "expiry warning")
        admin.manage(
            self.db,
            Args(
                action="suspect",
                key=KEY,
                first="2000-01-01Z",
                until="2099-01-01Z",
                evidence="synthetic incident",
            ),
        )
        self.assertTrue(
            self.db.execute(
                "SELECT bool_and(suspect) FROM wsprry_history.delivery_provenance"
            ).fetchone()[0]
        )
        with tempfile.TemporaryDirectory() as folder:
            central.issue(self.db, PI, Path(folder) / "replacement", KEY)
            self.assertTrue(
                self.db.execute(
                    "SELECT expires BETWEEN now()+interval '6 days 23 hours' AND now()+interval '7 days' FROM wsprry_history.station_key WHERE key_id=%s",
                    (KEY,),
                ).fetchone()[0]
            )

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
        from types import SimpleNamespace as Args

        from wsprry_history import admin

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

    def test_same_device_id_in_two_families_has_two_lanes(self):
        self.send()
        duplicate = self.grant["pico"]
        self.db.execute(
            "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(%s,'other Pi','fixture')",
            (duplicate,),
        )
        keys = self.db.execute(
            "SELECT executor_key FROM wsprry_history.transmission_executor WHERE executor=%s ORDER BY 1",
            (duplicate,),
        ).fetchall()
        self.assertEqual(keys, [("pi." + duplicate,), ("pico." + duplicate,)])
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.transmission_timeline WHERE executor_key=%s",
                ("pi." + duplicate,),
            ).fetchone(),
            (0,),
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
        from threading import Event, Thread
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
