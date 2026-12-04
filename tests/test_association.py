"""Hardware-free physical-frame, revision, both-feed, and published-view qualification."""

import copy
import io
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
from threading import Event
from unittest.mock import patch

import psycopg
import test_collector as fixtures
import test_reception as provider

from wsprry_history import association, feed, reception, storage
from wsprry_history.__main__ import main

SLOT, PI = fixtures.SLOT, fixtures.PI
ROOT = Path(__file__).resolve().parents[1]


def one_page(source, row):
    doc = copy.deepcopy(source)
    doc["pico"].update(records=[row], next=row["position"], head=row["position"])
    fixtures.receipt_page(doc["pico"])
    return doc


def enroll(db):
    for call in ("PJ4/AA0NT", "AA0NT/Q", "AA0NT/00", "<AA0NT>", "W9TEST"):
        db.execute(
            "INSERT INTO wsprry_history.call_period VALUES (%s,%s,3,%s,%s)",
            ("AA0NT" if call != "W9TEST" else call, call, SLOT, SLOT + 360),
        )
    db.execute(
        "INSERT INTO wsprry_history.receiver_period VALUES ('W1RX','RX1','A',3,%s,%s,'fixture')",
        (SLOT, SLOT + 360),
    )
    reception.plan(db, SLOT, SLOT + 120, "backfill", historical_direct=True)


def ordinary(db, slot, payload):
    storage.refresh(
        db, slot, 3, lambda *_: [feed.parse_row(r, slot, 3) for r in payload]
    )


def cli(slot=SLOT, sources="both"):
    from datetime import datetime, timezone

    args = [
        "report",
        "--slot",
        datetime.fromtimestamp(slot, timezone.utc).isoformat(),
        "--band",
        "3",
        "--sources",
        sources,
        "--station-only",
    ]
    output = io.StringIO()
    with redirect_stdout(output):
        main(args)
    return json.loads(output.getvalue())


@unittest.skipUnless(
    os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL"
)
class Associations(unittest.TestCase):
    setUp = fixtures.PostgreSQL.setUp

    def latest(self, slot=SLOT):
        return self.db.execute(
            "SELECT run_id,evidence FROM wsprry_history.match_current WHERE slot=%s AND band=3",
            (slot,),
        ).fetchone()

    def drain(self):
        return association.reconcile(self.db, 100)

    def test_late_rival_invalidation_replay_and_corrected_slot(self):
        native, pico = fixtures.examples()
        row = pico["pico"]["records"][1]
        store = lambda r: storage.ingest(self.db, PI, [one_page(pico, r)])
        store(row)
        report = fixtures.raw_spot(1, "PJ4/AA0NT", "")
        ordinary(self.db, SLOT, [report, dict(report, spot_id="37", rx_sign="W2RX")])
        self.drain()
        prior, old = self.latest()
        self.assertEqual(
            old["spot_counts"], {"matched": 2, "ambiguous": 0, "unmatched": 0}
        )
        self.assertEqual(old["completed_frames"], 1)
        storage.ingest(self.db, PI, [native])
        self.assertIsNone(self.latest())
        self.drain()
        self.assertEqual(self.latest()[1]["spot_counts"]["ambiguous"], 2)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.linked_candidate"
            ).fetchone()[0],
            4,
        )
        for r in self.latest()[1]["spots"]:
            self.assertEqual(
                (r["pre_filter"], r["post_filter"], r["independent_key"]), (2, 2, None)
            )
        marker = {
            k: v for k, v in row.items() if k not in ("completion", "boot_generation")
        }
        marker.update(
            kind="completion_conflict",
            coverage="unknown",
            position=row["position"].rsplit(".", 1)[0] + ".91",
        )
        store(marker)
        store(row)
        self.drain()
        self.assertEqual(self.latest()[1]["spot_counts"]["matched"], 2)
        self.assertTrue(
            any(
                x["reason"] == "receipt conflict"
                for x in self.latest()[1]["invalidations"]
            )
        )
        self.assertEqual(
            self.db.execute(
                "SELECT evidence FROM wsprry_history.match_run WHERE run_id=%s",
                (prior,),
            ).fetchone()[0],
            old,
        )
        ordinary(self.db, SLOT, [])
        ordinary(self.db, SLOT + 120, [dict(report, slot=SLOT + 120)])
        self.drain()
        self.assertFalse(self.latest()[1]["spots"])
        self.assertEqual(
            self.latest(SLOT + 120)[1]["spots"][0]["id"], report["spot_id"]
        )
        self.assertEqual(self.drain(), 0)

    def test_early_conflict_without_false_physical_row(self):
        n, p = fixtures.examples()
        row = p["pico"]["records"][1]
        marker = {
            k: v for k, v in row.items() if k not in ("completion", "boot_generation")
        }
        marker.update(
            kind="completion_conflict",
            coverage="unknown",
            position=row["position"].rsplit(".", 1)[0] + ".91",
        )
        storage.ingest(self.db, PI, [one_page(p, marker), one_page(p, row), n])
        ordinary(self.db, SLOT, [fixtures.raw_spot(4, "PJ4/AA0NT", "")])
        self.drain()
        self.assertEqual(self.latest()[1]["spots"][0]["status"], "matched")
        self.assertEqual(self.latest()[1]["spots"][0]["candidates"][0][0], "pi")
        self.assertTrue(self.latest()[1]["invalidations"])

    def test_bias_offsets_identity_and_unpositioned_competitor(self):
        _, p = fixtures.examples()
        row = p["pico"]["records"][1]
        storage.ingest(self.db, PI, [one_page(p, row)])
        reports = [
            dict(fixtures.raw_spot(i + 1, "PJ4/AA0NT", ""), hz=str(3570100 + offset))
            for i, offset in enumerate((-9, -5, 0, 5, 9))
        ]
        ordinary(self.db, SLOT, reports)
        self.drain()
        results = self.latest()[1]["spots"]
        self.assertEqual([r["post_filter"] for r in results], [0, 1, 1, 1, 0])
        self.assertEqual(
            [r["frequency_dependent"] for r in results],
            [True, False, False, False, True],
        )
        self.assertTrue(
            all(r["pre_filter"] == 1 and r["independent_key"] for r in results)
        )
        self.assertEqual(
            [int(r["support"][0]["residual_nhz"]) for r in results],
            [x * 10**9 for x in (-9, -5, 0, 5, 9)],
        )
        native, _ = fixtures.examples()
        self.db.execute(
            "INSERT INTO wsprry_history.observation_notice VALUES(%s,'fixture-loss',%s)",
            (
                PI,
                json.dumps(
                    {"stream": native["stream"], "coverage": {"state": "known_loss"}}
                ),
            ),
        )
        self.assertIsNone(self.latest())
        self.drain()
        self.assertTrue(
            all(
                r["status"] == "ambiguous"
                and r["coverage_blockers"]
                and r["independent_key"] is None
                for r in self.latest()[1]["spots"]
            )
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone(),
            (1,),
        )

        self.db.execute(
            "INSERT INTO wsprry_history.match_gap_bounds VALUES (%s,'fixture-loss',%s,%s,'independent UTC enclosure')",
            ("pi." + PI, SLOT + 120, SLOT + 240),
        )
        self.drain()
        self.assertEqual(self.latest()[1]["spot_counts"]["matched"], 3)
        self.db.execute(
            "INSERT INTO wsprry_history.observation_notice VALUES(%s,'another-loss',%s)",
            (
                PI,
                json.dumps(
                    {"stream": native["stream"], "coverage": {"state": "known_loss"}}
                ),
            ),
        )
        self.drain()
        self.assertEqual(self.latest()[1]["spot_counts"]["ambiguous"], 5)

    def test_pair_cycles_and_frequency_cannot_break_a_tie(self):
        native, pico = fixtures.examples()
        storage.ingest(self.db, PI, [pico])
        reports = [
            dict(fixtures.raw_spot(i + 1, "PJ4/AA0NT", ""), hz=str(3570100 + offset))
            for i, offset in enumerate((-2, 8))
        ]
        ordinary(self.db, SLOT, reports)
        ordinary(
            self.db,
            SLOT + 120,
            [dict(fixtures.raw_spot(13, "<PJ4/AA0NT>", "EM18IG"), slot=SLOT + 120)],
        )
        self.drain()
        for slot in (SLOT, SLOT + 120):
            matched = next(
                r for r in self.latest(slot)[1]["spots"] if r["status"] == "matched"
            )
            key = matched["candidates"][0]
            frame = next(f for f in self.latest(slot)[1]["frames"] if f["key"] == key)
            self.assertEqual(
                frame["frame"]["planned_start_utc_ns"], str((slot + 1) * 10**9)
            )
            self.assertEqual(frame["frame"]["type"], 2 if slot == SLOT else 3)
        for row in native["records"]:
            ctx = row.get("context") or row["terminal"]["context"]
            ctx["frequency"]["value"]["nhz"] = str(3570108 * 10**9)
        storage.ingest(self.db, PI, [native])
        self.drain()
        for report in self.latest()[1]["spots"]:
            self.assertEqual(
                (report["status"], report["pre_filter"], report["post_filter"]),
                ("ambiguous", 2, 1),
            )
            self.assertTrue(report["frequency_only_choice_refused"])
            self.assertIsNone(report["independent_key"])
        self.assertEqual(self.latest()[1]["completed_frames"], 5)

    def test_replica_with_disagreeing_assignments(self):
        enroll(self.db)
        _, pico = fixtures.examples()
        storage.ingest(self.db, PI, [pico])
        ordinary(self.db, SLOT, [provider.raw(1, tx_sign="PJ4/AA0NT", tx_loc="")])
        direct = provider.raw(2, True, tx_sign="PJ4/AA0NT", tx_loc="", mhz="3.570111")
        reception.work(self.db, "wd", "backfill", lambda *_: provider.page([direct]))
        self.db.execute("""INSERT INTO wsprry_history.reception_replica
            SELECT l.id,l.digest,w.id,w.site,w.receiver,w.digest,'independent fixture link'
            FROM wsprry_history.spot_revision l CROSS JOIN wsprry_history.extended_revision w""")
        self.drain()
        a = self.latest()[1]
        self.assertEqual(a["combined_reports"], 1)
        self.assertTrue(all(r["replica_assignment_disputed"] for r in a["spots"]))
        frame = next(f for f in a["frames"] if f["matched"])
        self.assertEqual(frame["summary"]["live"]["distinct_matched"], 1)
        self.assertIsNone(frame["summary"]["both"]["distinct_matched"])

    def test_concurrent_late_frame_during_publication(self):
        native, pico = fixtures.examples()
        storage.ingest(self.db, PI, [one_page(pico, pico["pico"]["records"][1])])
        ordinary(self.db, SLOT, [fixtures.raw_spot(1, "PJ4/AA0NT", "")])
        snapshot, finish, writer = Event(), Event(), Event()
        original = association.analyze

        def held(*args, **kwargs):
            result = original(*args, **kwargs)
            snapshot.set()
            self.assertTrue(finish.wait(10))
            return result

        def work():
            with psycopg.connect(autocommit=True) as db:
                return association.reconcile_one(db)

        def late():
            with psycopg.connect(autocommit=True) as db:
                writer.set()
                return storage.ingest(db, PI, [native])

        with (
            ThreadPoolExecutor(max_workers=2) as pool,
            patch.object(association, "analyze", held),
        ):
            published = pool.submit(work)
            try:
                self.assertTrue(snapshot.wait(10))
                arrived = pool.submit(late)
                self.assertTrue(writer.wait(10))
            finally:
                finish.set()
            self.assertTrue(published.result(timeout=15))
            arrived.result(timeout=15)
        self.assertIsNone(self.latest())
        self.drain()
        self.assertEqual(self.latest()[1]["spot_counts"]["ambiguous"], 1)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.match_run WHERE slot=%s", (SLOT,)
            ).fetchone(),
            (2,),
        )

    def test_one_revision_retains_scheduled_and_snapshot_provenance(self):
        enroll(self.db)
        raw = provider.raw(1, tx_sign="PJ4/AA0NT", tx_loc="")
        ordinary(self.db, SLOT, [raw])
        self.assertTrue(
            reception.work(self.db, "live", "backfill", lambda *_: provider.page([raw]))
        )
        self.drain()
        (report,) = self.latest()[1]["spots"]
        self.assertTrue(report["in_slot_snapshot"])
        self.assertIsNotNone(report["scan_id"])
        ordinary(self.db, SLOT, [])
        self.drain()
        (retained,) = self.latest()[1]["spots"]
        self.assertFalse(retained["in_slot_snapshot"])
        self.assertEqual(
            (report["revision"], report["scan_id"]),
            (retained["revision"], retained["scan_id"]),
        )
        self.assertEqual(retained["status"], "unmatched")

    def test_upgrade_populated_v3_and_idempotent_init(self):
        # Recreate the pre-upgrade schema in this test's private disposable database.
        with self.db.transaction():
            self.db.execute("DROP SCHEMA wsprry_history CASCADE")
            for name in ("schema", "foundation", "reception", "transmission"):
                self.db.execute((ROOT / "wsprry_history" / (name + ".sql")).read_text())
            self.db.execute(
                "CREATE TABLE wsprry_history.schema_version(version integer PRIMARY KEY,applied_at timestamptz DEFAULT now())"
            )
            self.db.execute(
                "INSERT INTO wsprry_history.schema_version(version) VALUES(1),(2),(3)"
            )
        _, p = fixtures.examples()
        storage.ingest(self.db, PI, [p])
        ordinary(self.db, SLOT, [fixtures.raw_spot(1, "AA0NT/00", "")])
        storage.initialize(self.db)
        self.drain()
        run, evidence = self.latest()
        self.assertEqual(evidence["spot_counts"]["matched"], 1)
        self.assertEqual(evidence["completed_frames"], 4)
        self.assertEqual(len(evidence["spots"][0]["candidates"]), 1)
        storage.initialize(self.db)
        self.assertEqual(self.drain(), 0)
        self.assertEqual(self.latest()[0], run)

    def test_source_profiles_replica_partial_and_slot_only_half(self):
        enroll(self.db)
        _, p = fixtures.examples()
        frame = p["pico"]["records"][1]
        storage.ingest(self.db, PI, [one_page(p, frame)])
        direct = provider.raw(
            1, True, tx_sign="PJ4/AA0NT", tx_loc="", mhz="3.570105000000001"
        )
        peer = provider.raw(2, tx_sign="PJ4/AA0NT", tx_loc="")
        ordinary(self.db, SLOT, [peer, fixtures.raw_spot(88, "W9TEST", "EN50")])
        self.assertTrue(
            reception.work(
                self.db, "wd", "backfill", lambda *_: provider.page([direct])
            )
        )
        self.drain()
        a = self.latest()[1]
        wd = next(x for x in a["spots"] if x["source"] == "wd")
        self.assertEqual((wd["status"], wd["post_filter"]), ("unmatched", 0))
        self.assertEqual(Decimal(wd["support"][0]["residual_nhz"]), 5000000001)
        self.assertIsNone(a["combined_reports"])
        self.db.execute(
            "INSERT INTO wsprry_history.match_tolerance VALUES('wd','W1RX','RX1',3,%s,%s,6,'bench fixture only')",
            (SLOT, SLOT + 120),
        )
        self.db.execute("""INSERT INTO wsprry_history.reception_replica
            SELECT l.id,l.digest,w.id,w.site,w.receiver,w.digest,'reviewed fixture' FROM wsprry_history.spot_revision l,
            wsprry_history.extended_revision w WHERE l.body->>'rx_sign'='W1RX'""")
        self.drain()
        a = self.latest()[1]
        self.assertEqual(
            a["spot_counts"], {"matched": 2, "ambiguous": 0, "unmatched": 1}
        )
        self.assertEqual(a["combined_reports"], 2)
        self.assertEqual(a["frames"][0]["summary"]["both"]["distinct_matched"], 1)
        self.assertEqual(a["completed_frames"], 1)
        self.assertEqual(a["spot_counts"], cli()["spot_counts"])
        self.db.execute(
            "UPDATE wsprry_history.rx_scan SET state='partial' WHERE source='wd' AND slot=%s",
            (SLOT,),
        )
        self.drain()
        f = self.latest()[1]["frames"][0]
        self.assertEqual((f["status"], f["coverage"]["wd"]), ("matched", "partial"))
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.linked_frame WHERE cycle=%s",
                (SLOT + 120,),
            ).fetchone(),
            (0,),
        )

    def test_empty_disputed_and_dashboard_queries(self):
        native, pico = fixtures.examples()
        storage.ingest(self.db, PI, [native, pico])
        ordinary(self.db, SLOT, [])
        self.drain()
        _, a = self.latest()
        for f in a["frames"]:
            if f["eligible"]:
                self.assertEqual(f["summary"]["live"]["status"], "no_collected_match")
                self.assertNotEqual(
                    f["summary"]["both"]["status"], "no_collected_match"
                )
        for p in json.loads((ROOT / "grafana/combined.json").read_text())["panels"]:
            q = p["targets"][0]["rawSql"]
            q = (
                q.replace("${source:sqlstring}", "'both'")
                .replace("${executor:sqlstring}", "'pi." + PI + "'")
                .replace("${frame:sqlstring}", "''")
                .replace("${baseline:sqlstring}", "''")
                .replace("$__timeFilter(f.event_time)", "true")
            )
            q = q.replace("$__timeFilter(event_time)", "true").replace(
                "$__timeFilter(to_timestamp(slot))", "true"
            )
            self.db.execute(q).fetchall()
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.linked_frame"
            ).fetchone(),
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.transmission_timeline"
            ).fetchone(),
        )
        self.db.execute("UPDATE wsprry_history.match_epoch SET matcher_version=0")
        self.assertGreater(self.drain(), 0)
        self.assertIsNotNone(self.latest())
