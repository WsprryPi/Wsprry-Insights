"""PostgreSQL and major-1 adapter integration. All transport and transmitter examples are software fixtures."""

import contextlib
import copy
import io
import json
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import psycopg
from psycopg import sql

from wsprry_history import feed, observation, storage
from wsprry_history.__main__ import main
from wsprry_history.matching import wspr_hash

ROOT = Path(__file__).resolve().parents[1]
SLOT = 1735689840
UTC = "2025-01-01T00:04:00Z"
PI = "2216ff4152264e9c83b3cdeaf378da4c"


def receipt_page(part):
    """Reconstruct the dense fixture's envelope after selecting its retained rows."""
    scope, high = observation.position_order(part["head"])
    first = observation.position_order(part["records"][0]["position"])[1]-1 if part["records"] else high
    end = observation.position_order(part["next"])[1]
    part.update(pi=part["records"][0]["pi"] if part["records"] else PI, origin=scope+".0", floor_ordinal="0", head_ordinal=str(high),
                after=f"{scope}.{first}", after_ordinal=str(first), next_ordinal=str(end))
    return part


def examples():
    captured = json.loads((ROOT / "tests/spot_matching/captures.json").read_bytes())
    native = captured["scheduled"]
    # An owned-page example derived from a simulator capture. Production always excludes the simulator.
    native["stream"]["executor_id"] = PI
    for row in native["records"]:
        ctx = row.get("context") or row["terminal"]["context"]
        ctx.update(
            executor_id=PI,
            trust="local_execution_owner",
            backend="rpi_gpio",
            profile={"state": "unavailable", "reason": "not_captured"},
        )
        idx = ctx["key"]["frame"]
        ctx["planned_start_utc_ns"]["value"] = str((SLOT + 120 * (idx - 1) + 1) * 10**9)
        ctx["frequency"]["value"]["nhz"] = "3570100000000000"
    remote = {"contract": observation.CONTRACT, "major": 1, "kind": "pico_page", "pico": receipt_page(captured["pico"])}
    return native, remote


def descriptor(native, remote):
    # A real descriptor's shape and matching envelope, with epochs for these two captured streams.
    desc = json.loads((ROOT / "tests/descriptor.json").read_bytes())
    desc.update(
        executor_id=PI, stream=native["stream"], window=native["window"], coverage=native["coverage"]
    )
    origin = remote["pico"]["head"].rsplit(".", 1)[0] + ".0"
    desc["sources"][-1]["state"] = "available"
    desc["pico"] = {
        "state": "available",
        "incarnation": "e" * 32,
        "head": remote["pico"]["head"],
        "origin": origin,
        "pi": PI,
        "floor_ordinal": "0",
        "head_ordinal": remote["pico"]["head_ordinal"],
        "coverage": "unknown",
    }
    return desc


def raw_spot(i, call, grid):
    return {
        "spot_id": str(2**63 + i),
        "slot": SLOT,
        "band": 3,
        "rx_sign": "K1ABC",
        "rx_loc": "EM12",
        "tx_sign": call,
        "tx_loc": grid,
        "hz": "3570100",
        "power": 37,
        "snr": -17,
        "drift": 0,
        "version": "fixture",
        "code": 1,
    }


def response(rows):
    return io.BytesIO(json.dumps({"rows": len(rows), "data": rows}).encode())


class Contract(unittest.TestCase):
    def test_hash_and_legacy_mode(self):
        self.assertEqual(wspr_hash("K0KLJ"), wspr_hash("AA0NT"))
        self.assertEqual(wspr_hash("AA0NT"), 19169)
        self.assertIsNone(
            feed.normalized(dict(raw_spot(1, "AA0NT", "EM18"), slot=1609459200, frequency=3570100)).code
        )

    def test_fetch_bounds_and_invalid_rows(self):
        row = raw_spot(1, "AA0NT", "EM18")
        for rows in (
            [row, dict(row, hz="3570200")],
            [dict(row, slot=SLOT + 120)],
            [dict(row, code=True)],
            [dict(row, spot_id=str(2**64))],
        ):
            with patch.object(feed, "urlopen", return_value=response(rows)), self.assertRaises(ValueError):
                feed.fetch(SLOT, 3)
        with (
            patch.object(feed, "MAX_ROWS", 1),
            patch.object(feed, "urlopen", return_value=response([row, row])),
            self.assertRaises(ValueError),
        ):
            feed.fetch(SLOT, 3)

    def test_paging_capture(self):
        native, remote = examples()
        desc = descriptor(native, remote)
        origin = desc["pico"]["origin"]
        mid = copy.deepcopy(remote)
        mid["pico"]["records"] = mid["pico"]["records"][:2]
        mid["pico"]["next"] = mid["pico"]["records"][-1]["position"]
        tail = copy.deepcopy(remote)
        tail["pico"]["records"] = tail["pico"]["records"][2:]
        receipt_page(mid["pico"])
        receipt_page(tail["pico"])
        replies = {
            ("describe", None): desc,
            ("read", native["window"]["oldest_start"]): native,
            ("read_pico", origin): mid,
            ("read_pico", mid["pico"]["next"]): tail,
        }
        self.assertEqual(
            list(observation.capture(PI, exchange=lambda op, pos=None: replies[op, pos])),
            [native, mid, tail],
        )
        with self.assertRaises(ValueError):
            list(observation.capture("1" * 32, exchange=lambda *args: desc))
        with self.assertRaises(ValueError):
            observation.check_page(mid, PI, mid["pico"]["next"])

    def test_replay_range_and_descriptor_binding(self):
        native, remote = examples()
        for target in ("read", "read_pico"):
            desc = descriptor(native, remote)
            regression = copy.deepcopy(native if target == "read" else remote)
            part = regression if target == "read" else regression["pico"]
            origin = desc["window"]["oldest_start"] if target == "read" else desc["pico"]["origin"]
            part.update(records=[], next=origin)
            if target == "read":
                regression["window"]["head"] = origin
                regression["more"] = False
            else:
                part["head"] = origin
                receipt_page(part)
            replies = iter([desc, regression] if target == "read" else [desc, native, regression])
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "head regressed"):
                list(observation.capture(PI, exchange=lambda *args, replies=replies: next(replies)))
        desc = descriptor(native, remote)
        desc["pico"]["incarnation"] = "f" * 32
        with self.assertRaisesRegex(ValueError, "incarnation"):
            list(observation.capture(PI, exchange=lambda *args: desc))
        native["window"]["oldest_start"] = native["next"]
        with self.assertRaisesRegex(ValueError, "retained replay window"):
            observation.check_page(native, PI)

    def test_u64_and_nonfinite_observation_fields(self):
        native, _ = examples()
        key = native["records"][2]["terminal"]["context"]["key"]
        key["run"] = str(2**64 - 1)
        observation.validate(native, "page")
        key["run"] = str(2**64)
        with self.assertRaises(ValueError):
            observation.validate(native, "page")
        with self.assertRaises(ValueError):
            observation.load(b'{"correction_ppm":1e500}')

    def test_reject_float_identities(self):
        native, remote = examples()
        for doc, field, key in (
            (native, native["stream"], "policy"),
            (native, native["records"][2]["terminal"]["context"]["key"], "frame"),
            (remote, remote["pico"]["records"][1]["completion"]["frame"], "advertised_dbm"),
        ):
            original = field[key]
            field[key] = float(original)
            with self.subTest(key=key), self.assertRaises(ValueError):
                observation.validate(doc, doc["kind"])
            field[key] = original


@unittest.skipUnless(
    os.getenv("HISTORY_TEST_ADMIN_DSN"), "set HISTORY_TEST_ADMIN_DSN for a disposable PostgreSQL database"
)
class PostgreSQL(unittest.TestCase):
    def setUp(self):
        admin = psycopg.connect(os.environ["HISTORY_TEST_ADMIN_DSN"], autocommit=True)
        self.addCleanup(admin.close)
        name = "history_test_" + uuid.uuid4().hex
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        self.db = psycopg.connect(os.environ["HISTORY_TEST_ADMIN_DSN"], dbname=name, autocommit=True)
        self.addCleanup(self.db.close)
        env = patch.dict(os.environ, {"PGDATABASE": name})
        env.start()
        self.addCleanup(env.stop)
        storage.initialize(self.db)

    def test_collect_replay_and_failure(self):
        native, remote = examples()

        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(args)
            return json.loads(out.getvalue())

        data = "\n".join(map(json.dumps, [native, remote])) + "\n"
        rows = [raw_spot(1, "AA0NT/Q", ""), raw_spot(2, "PJ4/AA0NT", ""), raw_spot(3, "K9QQ", "EN50")]
        for _ in range(2):
            with (
                patch("sys.stdin", io.TextIOWrapper(io.BytesIO(data.encode()))),
                patch.object(feed, "urlopen", return_value=response(rows)) as get,
            ):
                result = run("collect", "--pi", PI, "--band", "3", "--slot", UTC, "-")
                self.assertIn("db1.wspr.live", get.call_args.args[0])
            self.assertEqual(result["spot_counts"], {"matched": 1, "ambiguous": 1, "unmatched": 1})
            self.assertEqual(result["completed_frames"], 5)
            self.assertEqual(len(result["spots"][1]["candidates"]), 2)
            self.assertEqual({k[0] for k in result["spots"][1]["candidates"]}, {"pi", "pico"})
            self.assertIn("no_collected_match", {f["status"] for f in result["frames"]})
        self.assertEqual(run("report", "--band", "3", "--slot", UTC), result)
        late = copy.deepcopy(remote)
        r = late["pico"]["records"][1]
        for k in ("completion", "boot_generation"):
            del r[k]
        r.update(kind="completion_conflict", coverage="unknown")
        late["pico"]["records"] = [r]
        late["pico"]["next"] = r["position"]
        receipt_page(late["pico"])
        storage.ingest(self.db, PI, [observation.validate(late, "pico_page")])
        revised = storage.report(self.db, SLOT, 3, 5)
        self.assertEqual(revised["spot_counts"], {"matched": 2, "ambiguous": 0, "unmatched": 1})
        with (
            patch.object(feed, "urlopen", return_value=io.BytesIO(b'{"rows":3,"data":[')),
            self.assertRaises(ValueError),
        ):
            storage.refresh(self.db, SLOT, 3)
        stale = storage.report(self.db, SLOT, 3, 5)
        self.assertEqual(stale["fetch"], "fetch_failed")
        self.assertEqual(stale["spots"], revised["spots"])
        self.assertIsNotNone(stale["last_success"])
        with patch.object(feed, "urlopen", return_value=response([])):
            storage.refresh(self.db, SLOT, 3)
        self.assertFalse(storage.report(self.db, SLOT, 3, 5)["spots"])

    def test_producer_trust_and_receipt_rebinding(self):
        captured = json.loads((ROOT / "tests/spot_matching/captures.json").read_bytes())
        native = captured["scheduled"]
        pi = native["records"][0]["context"]["executor_id"]
        storage.ingest(self.db, pi, [observation.validate(native, "page")])
        self.assertEqual(self.db.execute("SELECT count(*) FROM wsprry_history.completed").fetchone()[0], 0)
        _, remote = examples()
        storage.ingest(self.db, PI, [remote])
        bad = copy.deepcopy(remote)
        bad["pico"]["records"][1]["boot_generation"] = "f" * 16
        storage.ingest(self.db, PI, [bad])
        self.assertEqual(storage.report(self.db, SLOT, 3, 5)["completed_frames"], 3)

    def test_conflicts_before_first_completion(self):
        self.check_conflict_order(conflict_first=True)

    def test_conflicts_after_first_completion(self):
        self.check_conflict_order(conflict_first=False)

    def check_conflict_order(self, conflict_first):
        native, remote = examples()
        a = copy.deepcopy(native["records"][2])
        a["seq"] = "7"
        a["terminal"].update(outcome="conflict", reason="contradictory_terminal", cleanup="unavailable")
        head = native["next"].rsplit(".", 1)[0] + ".0000000000000007"
        pi_late = dict(native, records=[a], next=head, window=dict(native["window"], head=head))
        r = remote["pico"]["records"][1]
        pos = r["position"].rsplit(".", 1)[0] + ".13"
        marker = {k: v for k, v in r.items() if k not in ("completion", "boot_generation")}
        marker.update(kind="completion_conflict", coverage="unknown", position=pos)
        pico_late = dict(remote, pico=receipt_page(dict(remote["pico"], records=[marker], next=pos, head=pos)))
        with patch.object(feed, "urlopen", return_value=response([raw_spot(1, "PJ4/AA0NT", "")])):
            storage.refresh(self.db, SLOT, 3)
        completions, markers = [native, remote], [pi_late, pico_late]
        first, second = (markers, completions) if conflict_first else (completions, markers)
        storage.ingest(self.db, PI, first)
        initial = storage.report(self.db, SLOT, 3, 5)
        self.assertEqual(initial["completed_frames"], 0 if conflict_first else 5)
        self.assertEqual(initial["spots"][0]["status"], "unmatched" if conflict_first else "ambiguous")
        for docs in (second, completions, markers):
            storage.ingest(self.db, PI, docs)
            result = storage.report(self.db, SLOT, 3, 5)
            self.assertEqual(result["completed_frames"], 3)
            self.assertEqual(result["spots"][0]["status"], "unmatched")

    def test_publication_position_cannot_be_rebound(self):
        native, remote = examples()
        storage.ingest(self.db, PI, [native, remote])
        native_copy = copy.deepcopy(native)
        for row in native_copy["records"]:
            (row.get("context") or row["terminal"]["context"])["key"]["run"] = "99"
        remote_copy = copy.deepcopy(remote)
        row = remote_copy["pico"]["records"][1]
        row["sequence"] = "91"
        row["completion"]["occurrence"] = "91"
        storage.ingest(self.db, PI, [native_copy, remote_copy, native, remote])
        self.assertEqual(storage.report(self.db, SLOT, 3, 5)["completed_frames"], 3)

    def test_fetch_failure_preserves_snapshot_and_publishes_failure(self):
        _, remote = examples()
        storage.ingest(self.db, PI, [remote])
        good = raw_spot(1, "AA0NT/Q", "")
        with patch.object(feed, "urlopen", return_value=response([good])):
            storage.refresh(self.db, SLOT, 3)
        prior = storage.report(self.db, SLOT, 3, 5)
        for data in (
            b'{"data":[],"rows":false}',
            response([dict(good, version="bad\0text")]).read(),
            response([dict(good, frequency="unused")]).read(),
        ):
            with self.subTest(data=data), patch.object(feed, "urlopen", return_value=io.BytesIO(data)):
                with self.assertRaises(ValueError):
                    storage.refresh(self.db, SLOT, 3)
                result = storage.report(self.db, SLOT, 3, 5)
                self.assertEqual(result["fetch"], "fetch_failed")
                self.assertEqual(result["last_success"], prior["last_success"])
                self.assertEqual(result["spots"], prior["spots"])

    def test_inconsistent_identity_never_wins_a_spot(self):
        native, remote = examples()
        # Independently corrupt the alias on one producer and the payload on the other.
        native["records"][2]["terminal"]["context"]["wspr"]["value"]["alternate_call"] = {
            "state": "known",
            "value": "K9QQ",
        }
        remote["pico"]["records"][1]["completion"]["frame"]["payload50"] = "0000000000000"
        storage.ingest(self.db, PI, [native, remote])
        with patch.object(
            feed, "urlopen", return_value=response([raw_spot(1, "PJ4/AA0NT", ""), raw_spot(2, "K9QQ", "")])
        ):
            storage.refresh(self.db, SLOT, 3)
        result = storage.report(self.db, SLOT, 3, 5)
        self.assertEqual(result["completed_frames"], 5)
        self.assertEqual(result["spot_counts"], {"matched": 0, "ambiguous": 0, "unmatched": 2})
        self.assertEqual(sum(f["status"] == "incomplete_frame_evidence" for f in result["frames"]), 2)

    def test_collision_after_conflict_stays_unmatched_across_pi_replay(self):
        _, remote = examples()
        one = remote["pico"]["records"][-1]
        rival = copy.deepcopy(one)
        rival["pico"] = "d" * 32
        rival["position"] = one["position"].rsplit(".", 1)[0] + ".13"
        rival["completion"]["frame"].update(hash_input="K0KLJ", station_call="<K0KLJ>")

        def page(row):
            return dict(
                remote, pico=receipt_page(dict(remote["pico"], records=[row], next=row["position"], head=row["position"]))
            )

        def status():
            rows = storage.report(self.db, SLOT, 3, 5)["spots"]
            return rows[0]["status"], len(rows[0]["candidates"])

        second_pi = "9" * 32
        duplicate = dict(one, pi=second_pi)
        storage.ingest(self.db, PI, [page(one), page(rival)])
        storage.ingest(self.db, second_pi, [page(duplicate)])
        with patch.object(feed, "urlopen", return_value=response([raw_spot(1, "<AA0NT>", "EM18IG")])):
            storage.refresh(self.db, SLOT, 3)
        self.assertEqual(status(), ("ambiguous", 2))
        marker = {k: v for k, v in one.items() if k not in ("completion", "boot_generation")}
        marker.update(
            kind="completion_conflict",
            coverage="unknown",
            position=one["position"].rsplit(".", 1)[0] + ".14",
        )
        storage.ingest(self.db, PI, [page(marker), remote])
        storage.ingest(self.db, second_pi, [page(duplicate)])
        self.assertEqual(status(), ("unmatched", 0))

    def test_fetch_cannot_overwrite_another_window(self):
        first = raw_spot(1, "AA0NT/Q", "")
        other = dict(raw_spot(2, "K9QQ", "EN50"), slot=SLOT + 120)

        def refresh(slot, rows):
            with patch.object(feed, "urlopen", return_value=response(rows)):
                storage.refresh(self.db, slot, 3)

        refresh(SLOT, [first])
        refresh(SLOT + 120, [other])
        for ids in ([dict(first, slot=SLOT + 120), other], [other, dict(first, slot=SLOT + 120)]):
            with self.assertRaisesRegex(ValueError, "another fetch window"):
                refresh(SLOT + 120, ids)
            for slot, expected, health in ((SLOT, first, "fetched"), (SLOT + 120, other, "fetch_failed")):
                report = storage.report(self.db, slot, 3, 5)
                self.assertEqual(report["fetch"], health)
                self.assertEqual([r["id"] for r in report["spots"]], [expected["spot_id"]])
        refresh(SLOT, [])
        refresh(SLOT + 120, [dict(first, slot=SLOT + 120), other])
        self.assertEqual(len(storage.report(self.db, SLOT + 120, 3, 5)["spots"]), 2)

    def test_concurrent_failed_refresh_preserves_success(self):
        # The reporting connection must see the old snapshot until publication.
        def refresh(retrieve):
            with psycopg.connect(autocommit=True) as db:
                storage.refresh(db, SLOT, 3, retrieve=retrieve)

        entered, release, second_started = Event(), Event(), Event()
        with patch.object(feed, "urlopen", return_value=response([raw_spot(1, "AA0NT/Q", "")])):
            rows = feed.fetch(SLOT, 3)

        def success(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("refresh test synchronization failed")
            return rows

        def fail(*args):
            raise TimeoutError("retry timed out")

        def retry():
            second_started.set()
            refresh(fail)

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(refresh, success)
            self.assertTrue(entered.wait(5))
            try:
                second = pool.submit(retry)
                self.assertTrue(second_started.wait(5))
                self.assertEqual(storage.report(self.db, SLOT, 3, 5)["fetch"], "not_fetched")
            finally:
                release.set()
            first.result(timeout=5)
            with self.assertRaisesRegex(ValueError, "timed out"):
                second.result(timeout=5)
        report = storage.report(self.db, SLOT, 3, 5)
        self.assertEqual(report["fetch"], "fetch_failed")
        self.assertIsNotNone(report["last_success"])
        self.assertEqual([r["id"] for r in report["spots"]], [str(2**63 + 1)])

    def test_collect_reports_failed_first_fetch_and_stale_snapshot(self):
        native, remote = examples()
        data = b"".join(json.dumps(page).encode() + b"\n" for page in (native, remote))
        for prior in (False, True):
            if prior:
                with patch.object(feed, "urlopen", return_value=response([raw_spot(1, "PJ4/AA0NT", "")])):
                    storage.refresh(self.db, SLOT, 3)
            out = io.StringIO()
            with (
                patch("sys.stdin", io.TextIOWrapper(io.BytesIO(data))),
                contextlib.redirect_stdout(out),
                patch.object(feed, "urlopen", side_effect=TimeoutError("upstream timed out")),
                self.assertRaisesRegex(ValueError, "timed out"),
            ):
                main(["collect", "--pi", PI, "--band", "3", "--slot", UTC, "-"])
            result = json.loads(out.getvalue())
            self.assertEqual(result["fetch"], "fetch_failed")
            self.assertEqual(result["completed_frames"], 5)
            self.assertEqual(result["spot_counts"]["ambiguous"], int(prior))
            self.assertEqual(bool(result["last_success"]), prior)
            self.assertNotIn("no_collected_match", {f["status"] for f in result["frames"]})

    def test_native_extended_type3_callsign(self):
        native, _ = examples()
        row = native["records"][-1]
        ctx = row["terminal"]["context"]
        ctx["key"]["frame"] = 1
        ctx["planned_start_utc_ns"]["value"] = str((SLOT + 1) * 10**9)
        w = ctx["wspr"]["value"]
        w.update(plan="type3_single", frame_count=1)
        for field in ("frame_callsign", "callsign"):
            w[field]["value"] = "<LONGCALL>"
        # WSPR-Reference encoding of <LONGCALL>, EM18IG, 37 dBm.
        w["payload50"]["value"] = "2540b8d2e299a"
        w["call_hash"]["value"] = wspr_hash("LONGCALL")
        storage.ingest(self.db, PI, [dict(native, records=[row])])
        with patch.object(feed, "urlopen", return_value=response([raw_spot(1, "<LONGCALL>", "EM18IG")])):
            storage.refresh(self.db, SLOT, 3)
        self.assertEqual(storage.report(self.db, SLOT, 3, 5)["spot_counts"]["matched"], 1)

    def test_conflicting_station_and_encoded_identities_stay_unassigned(self):
        native, remote = examples()
        native["records"][2]["terminal"]["context"]["wspr"]["value"]["callsign"]["value"] = "K9QQ"
        remote["pico"]["records"][1]["completion"]["frame"]["station_call"] = "K9QQ"
        storage.ingest(self.db, PI, [native, remote])
        with patch.object(feed, "urlopen", return_value=response([raw_spot(1, "PJ4/AA0NT", "")])):
            storage.refresh(self.db, SLOT, 3)
        result = storage.report(self.db, SLOT, 3, 5)
        self.assertEqual(result["completed_frames"], 5)
        self.assertEqual(result["spot_counts"]["unmatched"], 1)
        self.assertEqual(sum(r["status"] == "incomplete_frame_evidence" for r in result["frames"]), 2)

    def test_atomic_refusal(self):
        native, remote = examples()
        bad = copy.deepcopy(remote)
        bad["pico"]["records"][-1]["pi"] = "1" * 32
        with self.assertRaises(ValueError):
            storage.ingest(self.db, PI, [native, bad])
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM wsprry_history.frame_evidence").fetchone()[0], 0
        )
        for changed in (dict(native, major=2), dict(native, extra=True), dict(remote, major=True)):
            with self.assertRaises(ValueError):
                list(observation.pages(io.BytesIO(json.dumps(changed).encode())))
