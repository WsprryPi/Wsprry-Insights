"""Offline WD10 response, cache, and shipped dashboard acceptance."""

import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import psycopg
import test_collector

from wsprry_history import association, feed, storage, wd10

SLOT = 1796155200  # 2026-12-01 20:00 UTC


def spot(i):
    freq = 14097099 if i < 3 else 14097101
    return {
        "insights_slot": SLOT,
        "tx_sign": "aa0nt",
        "rx_sign": "kx4az/t" if i < 5 else f"W{i}RX",
        "rx_id": f"KA9Q_{i}" if i < 3 else f"KIWI_{i}",
        "band": 20,
        "frequency": str(freq),
        "insights_mhz": str(freq / 1e6),
        "frequency_mhz": freq / 1e6,
        "rx_loc": "EN82bi",
        "tx_loc": "EM18",
        "rx_lat": -999 if i == 5 else 42,
        "rx_lon": -83,
        "power": 23,
        "snr": -12,
        "code": 2,
        "drift": 0,
        "dt": 0.3,
        "rms_noise": None,
        "c2_noise": -142,
        "ov_count": 0,
        "version": None,
    }


def response(rows):
    return [
        json.dumps(dict(row, insights_total=str(len(rows)))).encode() + b"\n"
        for row in rows
    ]


class WD10Transport(unittest.TestCase):
    def test_get_and_truncation(self):
        sql = wd10.query("KX4AZ/T", SLOT, SLOT + 600)
        self.assertIn("upper(tx_sign)='KX4AZ/T'", sql)
        payload = b"".join(response([spot(0)]))
        with patch.object(wd10, "build_opener") as builder:
            opener = builder.return_value
            reply = io.BytesIO(payload)
            reply.status = 200
            reply.headers = {"Content-Length": str(len(payload))}
            opener.open.return_value = reply
            self.assertEqual(list(wd10.download(sql)), [payload])
            parsed = urlparse(opener.open.call_args.args[0])
            self.assertEqual(
                (parsed.scheme, parsed.netloc), ("http", "wd10.wsprdaemon.org")
            )
            self.assertEqual(parse_qs(parsed.query), {"query": [sql]})
            reply = io.BytesIO(payload)
            reply.status = 200
            reply.headers = {"Content-Length": str(len(payload) + 1)}
            opener.open.return_value = reply
            with self.assertRaisesRegex(ValueError, "truncated"):
                list(wd10.download(sql))


@unittest.skipUnless(
    os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL"
)
class WD10(unittest.TestCase):
    def setUp(self):
        test_collector.PostgreSQL.setUp(self)
        clock = patch.object(wd10.time, "time", return_value=SLOT + 86400)
        clock.start()
        self.addCleanup(clock.stop)

    def enroll(self):
        self.db.execute(
            "INSERT INTO wsprry_history.call_period VALUES ('AA0NT','AA0NT',14,%s,%s)",
            (SLOT, SLOT + 600),
        )
        wd10.plan(self.db, "AA0NT", SLOT, SLOT + 600)

    def ready(self):
        self.db.execute(
            "UPDATE wsprry_history.rx_provider SET resume_at=now() WHERE source='wd'"
        )

    def dashboard(self, panel, site="*", frame="range"):
        board = json.loads(
            (Path(__file__).parents[1] / "grafana/station.json").read_text()
        )
        sql = next(p for p in board["panels"] if p["id"] == panel)["targets"][0][
            "rawSql"
        ]
        for var, val in {
            "call": "AA0NT",
            "frame": frame,
            "band": "14",
            "receiver": site,
        }.items():
            sql = sql.replace("${" + var + ":sqlstring}", "'" + val + "'")
        sql = sql.replace("$__timeFilter(d.event_time)", "true").replace(
            "$__timeFilter(event_time)", "true"
        )
        return self.db.execute(sql).fetchall()

    def test_all_decodes_cache_and_drilldown(self):
        self.enroll()
        rows = [spot(i) for i in range(43)]

        def transport(sql):
            self.assertIn("FORMAT JSONEachRow", sql)
            self.assertIn("FROM wsprdaemon.spots", sql)
            self.assertIn(str(SLOT + 600), sql)
            self.assertNotIn(" LIMIT ", sql)
            return response(rows)

        self.assertTrue(wd10.work(self.db, "AA0NT", transport))
        self.assertEqual(self.dashboard(6)[:1], [(39, 43, 43, 2)])
        self.assertEqual(self.dashboard(6, "KX4AZ/T"), [(1, 5, 5, 2)])
        self.assertEqual(len(self.dashboard(5, "KX4AZ/T")), 5)
        self.assertEqual(len(self.dashboard(7)), 5)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.wd10_slot WHERE row_count=0"
            ).fetchone(),
            (4,),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT latitude,device FROM wsprry_history.reception_detail WHERE reporter='W5RX'"
            ).fetchone(),
            (None, None),
        )
        producer = (
            Path(
                os.environ.get(
                    "HISTORY_PI_SOURCE", test_collector.ROOT.parent / "WsprryPi"
                )
            )
            / "docs/development/history-observation/correction-examples.json"
        )
        native = json.loads(producer.read_text())["read"][0]
        context = native["terminal"]["context"]
        context["planned_start_utc_ns"]["value"] = str((SLOT + 1) * 10**9)
        page, _ = test_collector.examples()
        with self.db.transaction():
            storage.ingest_row(self.db, test_collector.PI, page["stream"], native)
        ordinary = dict(
            test_collector.raw_spot(1, "AA0NT", "EM18"),
            rx_sign="KX4AZ/T",
            slot=SLOT,
            band=14,
            hz="14097099",
        )
        storage.refresh(
            self.db, SLOT, 14, lambda *_: [feed.parse_row(ordinary, SLOT, 14)]
        )
        association.reconcile(self.db)
        (frame,) = self.db.execute(
            "SELECT frame_id FROM wsprry_history.linked_frame WHERE cycle=%s", (SLOT,)
        ).fetchone()
        self.assertEqual(len(self.dashboard(5, frame=frame)), 43)
        self.assertEqual(self.dashboard(6, "KX4AZ/T", frame), [(1, 5, 5, 2)])
        self.assertEqual(
            self.db.execute(
                "SELECT DISTINCT overlap FROM wsprry_history.reception_overlap WHERE reporter='KX4AZ/T'"
            ).fetchall(),
            [("unresolved",)],
        )
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.linked_report WHERE report->>'credit'='WsprDaemon (http://wsprdaemon.org)'"
            ).fetchone(),
            (43,),
        )
        self.assertEqual(
            self.db.execute(
                """SELECT row_count FROM wsprry_history.reception_coverage
            WHERE source='wd' AND event_time=to_timestamp(%s) AND band=14""",
                (SLOT,),
            ).fetchone(),
            (43,),
        )
        self.ready()
        wd10.plan(self.db, "AA0NT", SLOT, SLOT + 600)
        self.assertFalse(
            wd10.work(self.db, "AA0NT", lambda *_: self.fail("cached request"))
        )
        wd10.plan(self.db, "AA0NT", SLOT, SLOT + 120, repair=True)
        changed = dict(rows[0], snr=-9)
        wd10.work(self.db, "AA0NT", lambda *_: response(rows + [rows[0], changed]))
        self.assertEqual(self.dashboard(6, "KX4AZ/T"), [(1, 5, 7, 2)])
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.reception_revision WHERE disputed"
            ).fetchone(),
            (2,),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.extended_revision"
            ).fetchone(),
            (44,),
        )
        self.ready()
        wd10.plan(self.db, "AA0NT", SLOT + 120, SLOT + 240, repair=True)
        late = dict(spot(50), insights_slot=SLOT + 120)
        wd10.work(self.db, "AA0NT", lambda *_: response([late]))
        self.assertEqual(len(self.dashboard(5)), 45)
        self.assertEqual(len(self.dashboard(5, frame=frame)), 44)

    def test_failure_restart_and_pacing(self):
        self.enroll()
        wd10.work(
            self.db, "AA0NT", lambda *_: [b"Code: 60. DB::Exception: test fixture"]
        )
        self.assertEqual(
            self.db.execute(
                "SELECT DISTINCT state,last_success FROM wsprry_history.wd10_slot"
            ).fetchall(),
            [("error", None)],
        )
        wd10.plan(self.db, "AA0NT", SLOT, SLOT + 120, repair=True)
        self.assertFalse(
            wd10.work(self.db, "AA0NT", lambda *_: self.fail("early retry"))
        )
        self.ready()
        with self.assertRaises(KeyboardInterrupt):
            wd10.work(
                self.db, "AA0NT", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt())
            )
        self.assertFalse(
            wd10.work(self.db, "AA0NT", lambda *_: self.fail("restart bypassed pacing"))
        )
        self.ready()
        wd10.work(self.db, "AA0NT", lambda *_: response([spot(0)]) + [b'{"partial":'])
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.wd10_capture"
            ).fetchone(),
            (0,),
        )

    def test_parallel_worker_and_revoked_enrollment(self):
        self.enroll()
        with psycopg.connect(self.db.info.dsn, autocommit=True) as second:

            def read(*args):
                self.assertFalse(
                    wd10.work(
                        second, "AA0NT", lambda *_: self.fail("concurrent request")
                    )
                )
                second.execute("DELETE FROM wsprry_history.call_period")
                return response([spot(0)])

            wd10.work(self.db, "AA0NT", read)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM wsprry_history.extended_revision"
            ).fetchone(),
            (0,),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT DISTINCT state FROM wsprry_history.wd10_slot"
            ).fetchall(),
            [("error",)],
        )
