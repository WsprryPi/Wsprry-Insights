"""Slice B software fixtures. All upstream reads are supplied in memory."""

import io
import json
import os
import re
import unittest
from pathlib import Path
from urllib.error import HTTPError

import test_collector as collector

from wsprry_history import reception, storage
from wsprry_history.feed import parse_row

SLOT = collector.SLOT
BIG = 2**63 + 25


def raw(i, extended=False, **changes):
    row = collector.raw_spot(i, "K1ABC", "FN31")
    row.update(spot_id=str(BIG + i), rx_sign="W1RX", rx_loc="EM12AB")
    if extended:
        row.update(
            receiver="RX1",
            wd_pkt_mode=2,
            mhz="3.5701002",
            dt=0.3,
            metric=54,
            c2_noise=-143.7,
            rms_noise=-141.2,
            ov_count=0,
            rx_status="fixture",
        )
    return dict(row, **changes)


def page(rows):
    return json.dumps({"rows": len(rows), "data": rows}).encode()


@unittest.skipUnless(
    os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL"
)
class Reception(unittest.TestCase):
    setUp = collector.PostgreSQL.setUp

    def enroll(self):
        db = self.db
        for call in ("K1ABC", "K2XYZ"):
            db.execute(
                "INSERT INTO wsprry_history.call_period VALUES (%s,%s,3,%s,%s)",
                (call, call, SLOT, SLOT + 86400 * 2),
            )
        for rx in ("RX1", "RX2"):
            db.execute(
                """INSERT INTO wsprry_history.receiver_period VALUES ('W1RX',%s,%s,3,%s,%s,'operator fixture')""",
                (rx, "dev-" + rx, SLOT, SLOT + 120),
            )
        reception.plan(db, SLOT, SLOT + 120, "backfill", historical_direct=True)

    def scan(self, source, pages, size=2):
        self.db.execute(
            "UPDATE wsprry_history.rx_scan SET state='pending',retry_at=NULL WHERE source=%s",
            (source,),
        )
        queries = []
        seq = iter(pages)

        def read(provider, sql, remaining, deadline):
            queries.append(sql)
            data = next(seq)
            if isinstance(data, Exception):
                raise data
            return data if isinstance(data, bytes) else page(data)

        self.assertTrue(reception.work(self.db, source, "backfill", read, size))
        return queries

    def state(self, source):
        return self.db.execute(
            """SELECT state,last_success IS NOT NULL,row_count FROM wsprry_history.rx_scan
             WHERE source=%s ORDER BY attempted_at DESC NULLS LAST LIMIT 1""",
            (source,),
        ).fetchone()

    def test_cap_replay_late_and_atomic_failure(self):
        self.enroll()
        for n in (1, 2, 3):
            rows = [raw(i) for i in range(1, n + 1)]
            pages = [rows] if n <= 2 else [rows, rows[2:]]
            queries = self.scan("live", pages)
            self.assertEqual(self.state("live"), ("complete", True, n))
            self.assertIn("LIMIT 3", queries[0])
            if n == 3:
                self.assertIn(f"id>{BIG + 2}", queries[1])
        self.scan("live", [[raw(0), raw(1), raw(2)], [raw(2), raw(3)]])
        self.assertEqual(self.state("live"), ("complete", True, 4))
        self.scan("live", [[raw(5), raw(6), raw(7)], b'{"data":'])
        self.assertEqual(self.state("live"), ("error", True, 4))
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.spot_revision"
            ).fetchone(),
            (4,),
        )
        self.scan("live", [[raw(8), raw(8)]])
        self.assertEqual(self.state("live"), ("partial", True, 4))

    def test_overlap_roster_noise_and_disputed_revision(self):
        self.enroll()
        self.scan("live", [[raw(1), raw(2, code=2)]])
        ext = [raw(1, True), raw(1, True, receiver="RX2")]
        self.scan("wd", [ext])
        self.assertEqual(
            self.db.execute(
                """SELECT array_agg(overlap ORDER BY overlap) FROM wsprry_history.reception_overlap"""
            ).fetchone()[0],
            ["unresolved"] * 3,
        )
        self.db.execute("""INSERT INTO wsprry_history.reception_replica
            SELECT a.id,a.digest,b.id,b.site,b.receiver,b.digest,'fixture provenance' FROM wsprry_history.spot_revision a,
            wsprry_history.extended_revision b WHERE a.id=b.id AND b.receiver='RX1'""")
        self.assertEqual(
            self.db.execute("""SELECT count(*) FROM wsprry_history.reception_overlap
            WHERE overlap='verified replica' AND representative""").fetchone(),
            (1,),
        )
        self.assertEqual(
            self.db.execute("""SELECT count(*) FILTER (WHERE overlap='unresolved'),
                  count(*) FILTER (WHERE representative) FROM wsprry_history.reception_overlap""").fetchone(),
            (0, 2),
        )
        self.assertEqual(
            self.db.execute(
                """SELECT DISTINCT body->>'frequency_mhz' FROM wsprry_history.extended_revision"""
            ).fetchone(),
            ("3.5701002",),
        )
        self.scan("wd", [[{"noise": -143, "receiver": "RX1"}]])
        self.assertEqual(self.state("wd"), ("error", True, 2))
        self.scan("live", [[raw(1, snr=-9)]])
        self.scan("live", [[raw(1)]])
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.reception_revision WHERE disputed"
            ).fetchone(),
            (2,),
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone(),
            (0,),
        )

    def test_failed_provider_and_changed_scope(self):
        self.enroll()
        self.scan(
            "wd",
            [HTTPError("fixture", 429, "wait", {"Retry-After": "180"}, io.BytesIO())],
        )
        self.assertEqual(self.state("wd"), ("error", False, None))
        self.assertFalse(reception.work(self.db, "wd", "backfill"))
        self.scan("live", [[raw(1, tx_sign="UNRELATED")]])
        self.assertEqual(self.state("live"), ("error", False, None))
        self.scan("live", [[]])
        self.assertEqual(self.state("live"), ("complete", True, 0))
        self.db.execute("DELETE FROM wsprry_history.call_period WHERE callsign='K2XYZ'")
        self.scan("live", [])
        self.assertEqual(self.state("live")[0], "obsolete")

    def test_restart_after_interruption(self):
        self.enroll()

        def interrupt(*args):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            reception.work(self.db, "live", "backfill", interrupt)
        self.assertEqual(self.state("live"), ("running", False, None))
        reception.work(self.db, "live", "backfill", lambda *args: page([raw(1)]))
        self.assertEqual(self.state("live"), ("complete", True, 1))

    def test_historical_correction_crossing_date_and_band(self):
        self.enroll()
        self.scan("live", [[raw(1)]])
        later = SLOT + 86400
        self.db.execute(
            "INSERT INTO wsprry_history.call_period VALUES ('K1ABC','K1ABC',14,%s,%s)",
            (later, later + 120),
        )
        reception.plan(self.db, later, later + 120, "backfill", historical_direct=True)
        self.db.execute(
            "UPDATE wsprry_history.rx_scan SET state='complete' WHERE band=3 AND source='live'"
        )
        reception.work(
            self.db,
            "live",
            "backfill",
            lambda *args: page([raw(1, slot=later, band=14, hz="14097102")]),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.reception_revision WHERE disputed"
            ).fetchone(),
            (2,),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.reception_overlap"
            ).fetchone(),
            (0,),
        )

    def test_panel_queries_and_filters(self):
        self.enroll()
        self.scan("live", [[raw(1), raw(2)]])
        self.scan("wd", [[raw(1, True)]])
        path = Path(__file__).resolve().parents[1] / "grafana/reception.json"
        for panel in json.loads(path.read_text())["panels"]:
            for provider in ("wd", "live"):
                sql = panel["targets"][0]["rawSql"].replace(
                    "${provider:sqlstring}", "'" + provider + "'"
                )
                sql = sql.replace("${call:sqlstring}", "'K1ABC'").replace(
                    "${band:sqlstring}", "'3'"
                )
                sql = sql.replace("${reporter:sqlstring}", "'W1RX'")
                sql = re.sub(
                    r"\$__timeFilter\(event_time\)", "event_time>=to_timestamp(0)", sql
                )
                with self.subTest(panel=panel["title"], provider=provider):
                    rows = self.db.execute(sql).fetchall()
                    if panel["title"] == "Reception by band":
                        self.assertEqual(
                            rows, [(3, 1, 1, 1 if provider == "wd" else 2)]
                        )
                    elif panel["title"] == "Receiver locations":
                        self.assertAlmostEqual(rows[0][2], 32.0625)

    def test_station_map_accounts_for_unmapped_and_disputed_spots(self):
        self.enroll()
        self.scan("live", [[raw(1), raw(2, rx_loc=""), raw(3)], [raw(3)]])
        self.scan("live", [[raw(3, snr=-12)]])
        board = json.loads((Path(__file__).resolve().parents[1] / "grafana/station.json").read_text())
        def execute(panel, target=0):
            sql = next(p for p in board["panels"] if p["id"] == panel)["targets"][target]["rawSql"]
            for key, value in {"call": "K1ABC", "band": "3", "frame": "range", "receiver": "*"}.items():
                sql = sql.replace("${" + key + ":sqlstring}", repr(value))
            return self.db.execute(re.sub(r"\$__timeFilter\([\w.]+\)", "true", sql)).fetchall()

        self.assertEqual(execute(2), [(0, 3, 1, 2, 1)])
        self.assertEqual(len(execute(1)), 1)
        self.assertEqual(len(execute(1, 1)), 1)
        self.assertEqual(execute(1, 2), [])
        details = execute(3)
        self.assertEqual(len(details), 4)  # Both disputed revisions remain inspectable.
        self.assertEqual({row[2] for row in details}, {str(BIG + i) for i in (1, 2, 3)})
        self.assertEqual({row[10] for row in details}, {"Mapped", "Missing receiver locator", "Disputed revision"})

    def test_aggregate_limits_and_dense_partial(self):
        self.enroll()
        rows = [raw(i) for i in range(5)]
        self.scan("live", [rows[i : i + 2] for i in range(4)], size=1)
        self.assertEqual(self.state("live"), ("partial", False, None))
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.spot_revision"
            ).fetchone(),
            (0,),
        )
        for _ in range(reception.RPM["live"] - 4):
            reception.reserve(self.db, "live")
        with self.assertRaises(reception.Deferred):
            reception.reserve(self.db, "live")
        reception.reserve(self.db, "wd")

    def test_legacy_mode_and_receiver_replacement(self):
        self.enroll()
        self.db.execute(
            """INSERT INTO wsprry_history.receiver_period VALUES
           ('W1RX','RX1','new-device',3,%s,%s,'replacement fixture')""",
            (SLOT + 120, SLOT + 240),
        )
        self.db.execute(
            """INSERT INTO wsprry_history.receiver_reference VALUES
           ('dev-RX1','ref',%s,%s,'verified','locked',0.1,'independent fixture evidence'),
           ('new-device','ref2',%s,%s,'verified','unknown',0.1,'missing lock')""",
            (SLOT, SLOT + 120, SLOT + 120, SLOT + 240),
        )
        self.scan("wd", [[raw(1, True)]])
        reception.plan(self.db, SLOT + 120, SLOT + 240, "backfill", historical_direct=True)
        reception.work(
            self.db,
            "wd",
            "backfill",
            lambda *args: page([raw(2, True, slot=SLOT + 120)]),
        )
        self.assertEqual(
            self.db.execute("""SELECT device,reference_state FROM wsprry_history.reception_detail
            ORDER BY epoch""").fetchall(),
            [("dev-RX1", "verified"), ("new-device", "unavailable")],
        )
        old = 1609459200
        self.db.execute(
            "INSERT INTO wsprry_history.call_period VALUES ('K1ABC','K1ABC',3,%s,%s)",
            (old, old + 120),
        )
        reception.plan(self.db, old, old + 120, "backfill", historical_direct=True)
        self.db.execute(
            "UPDATE wsprry_history.rx_scan SET state='complete' WHERE slot<>%s", (old,)
        )
        reception.work(
            self.db, "live", "backfill", lambda *args: page([raw(0, slot=old)])
        )
        reception.work(
            self.db,
            "wd",
            "backfill",
            lambda *args: self.fail("unenrolled network request"),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT mode FROM wsprry_history.reception_detail WHERE epoch=%s",
                (old,),
            ).fetchone(),
            ("legacy/ambiguous",),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT state FROM wsprry_history.rx_scan WHERE slot=%s AND source='wd'",
                (old,),
            ).fetchone(),
            ("unavailable",),
        )

    def test_enrollment_revoked_in_flight(self):
        self.enroll()

        def revoke(*args):
            self.db.execute(
                "DELETE FROM wsprry_history.receiver_period WHERE receiver='RX1'"
            )
            return page([raw(1, True)])

        reception.work(self.db, "wd", "backfill", revoke)
        self.assertEqual(self.state("wd"), ("obsolete", False, None))
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.extended_revision"
            ).fetchone(),
            (0,),
        )

    def test_ambiguous_alias_and_retry_limit(self):
        self.enroll()
        self.db.execute(
            "INSERT INTO wsprry_history.call_period VALUES ('K3ABC','K1ABC',3,%s,%s)",
            (SLOT, SLOT + 120),
        )
        self.scan("live", [[raw(2)]])
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.reception_detail"
            ).fetchone(),
            (0,),
        )
        for _ in range(4):
            self.scan("wd", [[raw(1, True, rx_status="\ud800")]])
        self.assertTrue(
            self.db.execute(
                "SELECT retry_at='infinity' FROM wsprry_history.rx_scan WHERE source='wd'"
            ).fetchone()[0]
        )
        self.assertFalse(reception.work(self.db, "wd", "backfill"))
        reception.plan(self.db, SLOT, SLOT + 120, "backfill", historical_direct=True)
        self.scan("wd", [[raw(2, True)]])
        self.assertEqual(self.state("wd"), ("complete", True, 1))

    def test_lookahead_disappears_and_mixed_reference_evidence(self):
        self.enroll()
        self.scan("live", [[raw(1), raw(2), raw(3)], []])
        self.assertEqual(self.state("live"), ("partial", False, None))
        for device, state in (("dev-RX1", "suspect"), ("dev-RX2", "expired")):
            self.db.execute(
                "INSERT INTO wsprry_history.receiver_reference VALUES (%s,'shared',%s,%s,%s,'unknown',NULL,'operator fixture')",
                (device, SLOT, SLOT + 120, state),
            )
        self.scan("wd", [[raw(1, True), raw(1, True, receiver="RX2")]])
        self.assertEqual(
            self.db.execute(
                "SELECT reference_state FROM wsprry_history.reception_detail ORDER BY receiver"
            ).fetchall(),
            [("suspect",), ("expired",)],
        )

    def test_rolling_schedule_coalesces_and_keeps_independent_lanes(self):
        db = self.db
        end = db.execute(
            "SELECT floor(extract(epoch FROM now())/120)::bigint*120"
        ).fetchone()[0]
        for call in ("K1ABC", "K2XYZ"):
            db.execute(
                "INSERT INTO wsprry_history.call_period VALUES (%s,%s,14,%s,%s)",
                (call, call, end - 86400, end),
            )
        for _ in range(2):
            reception.schedule(db, end + 5)
        self.assertEqual(
            db.execute(
                "SELECT lane,source,count(*) FROM wsprry_history.rx_scan GROUP BY 1,2 ORDER BY 1,2"
            ).fetchall(),
            [
                ("live", "live", 1),
                ("recent", "live", 720),
            ],
        )
        for lane in ("live", "recent"):
            self.assertTrue(reception.work(db, "live", lane, lambda *args: page([])))
            self.assertFalse(
                reception.work(db, "wd", lane, lambda *args: self.fail("no roster"))
            )
        self.assertEqual(
            db.execute(
                "SELECT count(*) FROM wsprry_history.rx_scan WHERE state='complete' AND row_count=0"
            ).fetchone(),
            (2,),
        )
        for until in (end, end + 60, end + 8 * 86400):
            with self.assertRaises(ValueError):
                reception.plan(db, end, until, "backfill", historical_direct=True)

    def test_version_one_snapshot_survives_upgrade(self):
        db = self.db
        db.execute("DROP SCHEMA wsprry_history CASCADE")  # Isolated per-test database.
        sql_dir = Path(storage.__file__).parent
        db.execute((sql_dir / "schema.sql").read_text())
        row = parse_row(raw(5), SLOT, 3)
        db.execute(
            "INSERT INTO wsprry_history.spot VALUES (%s,%s,3,%s)",
            (row["id"], SLOT, json.dumps(row)),
        )
        db.execute(
            "INSERT INTO wsprry_history.fetch_window VALUES (%s,3,'2025-02-02 UTC','2025-02-01 UTC','old failure')",
            (SLOT,),
        )
        db.execute((sql_dir / "foundation.sql").read_text())
        db.execute(
            "CREATE TABLE wsprry_history.schema_version (version int PRIMARY KEY,applied_at timestamptz DEFAULT now())"
        )
        db.execute("INSERT INTO wsprry_history.schema_version(version) VALUES(1)")
        storage.initialize(db)
        self.enroll()
        self.assertEqual(
            db.execute(
                """SELECT parser,first_scan,observed_at='2025-02-01 UTC' FROM wsprry_history.reception_detail"""
            ).fetchall(),
            [("slot-v1", None, True)],
        )
        self.assertEqual(
            db.execute(
                """SELECT state,detail,last_success='2025-02-01 UTC' FROM wsprry_history.reception_coverage WHERE lane='slot command' AND callsign='K1ABC'"""
            ).fetchone(),
            ("error", "old failure", True),
        )
        self.scan("live", [[raw(5)]])
        self.assertEqual(
            db.execute(
                "SELECT count(*) FROM wsprry_history.reception_revision"
            ).fetchone(),
            (1,),
        )

    def test_body_and_time_budgets_preserve_prior_success(self):
        from unittest.mock import patch

        self.enroll()
        self.scan("live", [[raw(1)]])
        with patch.object(reception, "MAX_BYTES", 100):
            self.scan("live", [[raw(2)]])
        self.assertEqual(self.state("live"), ("partial", True, 1))
        with patch.object(reception, "MAX_SECONDS", 0):
            self.scan("live", [[raw(2)]])
        self.assertEqual(self.state("live"), ("partial", True, 1))
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.spot_revision"
            ).fetchone(),
            (1,),
        )
