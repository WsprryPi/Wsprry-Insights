"""Slice A qualification against pinned producer documents and real PostgreSQL."""

import contextlib
import hashlib
import io
import json
import os
import struct
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import test_collector as collector

from wsprry_history import observation, storage


class ProducerFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pi = Path(os.environ.get("HISTORY_PI_SOURCE", collector.ROOT.parent / "WsprryPi"))
        handoff = pi / "docs/development/history-observation"
        bundled = Path(observation.__file__).with_name("contract-1.schema.json")
        if bundled.read_bytes() != (handoff / bundled.name).read_bytes():
            raise AssertionError("bundled contract differs from producer schema")
        data = (handoff / "fixtures.json").read_bytes()
        if (
            hashlib.sha256(data).hexdigest()
            != "5cd8928c15fe6183758eb0efa589d6670decb2dc96f34090d32f2a9afa692b28"
        ):
            raise AssertionError("use the fixture corpus at the reviewed WsprryPi pin")
        cls.fixtures = json.loads(data)

    @staticmethod
    def check(doc):
        # The native and remote fixture producers have different enrolled Pi IDs.
        if "op" in doc:
            if not observation.VALIDATOR.is_valid(doc):
                raise ValueError("invalid request")
            return
        kind = doc["kind"]
        observation.validate(doc, kind)
        if kind == "descriptor" and doc["executor_id"] != "3" * 32:
            raise ValueError("unexpected descriptor executor")
        if kind in ("descriptor", "snapshot"):
            observation.check_native_window(doc)
            for active in doc.get("active", []):
                observation.check_context(active["context"], "3" * 32)
        elif kind == "pico_page" and doc["pico"]["state"] == "expired":
            observation.pico_expiry(doc, "2" * 32, doc["pico"]["after"])
        elif kind in ("page", "pico_page"):
            observation.check_page(doc, ("3" if kind == "page" else "2") * 32)

    def test_document_corpus(self):
        for group in ("valid_documents", "invalid_documents"):
            for example in self.fixtures[group]:
                with self.subTest(case=example["case"]):
                    if group == "valid_documents":
                        self.check(example["document"])
                    else:
                        with self.assertRaises(ValueError):
                            self.check(example["document"])

    def test_pico_manual_correction_consistency(self):
        record = next(row["document"] for row in self.fixtures["valid_documents"]
                      if row["case"] == "Pico Type 2 frame with unencoded locator")
        # Copy the document so subsequent corpus tests see the published fixture.
        page = json.loads(json.dumps(record))
        correction = page["pico"]["records"][0]["completion"]["frame"]["rf_correction"]
        correction["source"] = "manual"
        with self.assertRaisesRegex(ValueError, "manual RF correction"):
            self.check(page)
        correction["manual_ppb"] = correction["effective_ppb"]
        self.check(page)

    def test_request_framing(self):
        # These are request-side vectors. Exercise the envelope, consumer JSON
        # reader and closed request schema without opening a producer endpoint.
        for example in self.fixtures["request_frames"]:
            with self.subTest(case=example["case"]):
                if "hex" in example:
                    wire = bytes.fromhex(example["hex"])
                else:
                    body = example["body"].encode().ljust(example["pad_body_spaces_to_wire_bytes"] - 4)
                    wire = struct.pack("!I", len(body)) + body
                result = "malformed_frame"
                if 4 < len(wire) <= 8192 and struct.unpack("!I", wire[:4])[0] == len(wire) - 4:
                    try:
                        doc = observation.load_observation(wire[4:])
                    except ValueError:
                        result = "invalid_json"
                    else:
                        result = "valid" if observation.VALIDATOR.is_valid(doc) else "invalid_request"
                self.assertEqual(result, example["result"])

    def test_peer_and_response_framing(self):
        body = b'{"kind":"test"}'
        for uid, size, tail, success in (
            (0, len(body), b"", True),
            (12, len(body), b"", False),
            (0, 0, b"", False),
            (0, 131069, b"", False),
            (0, len(body), b"x", False),
            (0, len(body) + 1, b"", False),
        ):
            with self.subTest(uid=uid, size=size, tail=tail):
                peer = MagicMock()
                peer.getsockopt.return_value = struct.pack("3i", 17, uid, 1)
                wire = io.BytesIO(struct.pack("!I", size) + body + tail)
                peer.recv.side_effect = wire.read
                with (
                    patch.object(observation, "endpoint", return_value=contextlib.nullcontext("/fixture")),
                    patch.object(observation.socket, "socket", return_value=contextlib.nullcontext(peer)),
                    patch.object(observation.socket, "SO_PEERCRED", 17, create=True),
                ):
                    if success:
                        self.assertEqual(observation.request("describe"), {"kind": "test"})
                        sent = peer.sendall.call_args.args[0]
                        self.assertEqual(int.from_bytes(sent[:4], "big"), len(sent) - 4)
                        self.assertEqual(json.loads(sent[4:])["op"], "describe")
                        peer.shutdown.assert_called_once_with(observation.socket.SHUT_WR)
                    else:
                        with self.assertRaises(ValueError):
                            observation.request("describe")
                    if uid:
                        peer.sendall.assert_not_called()

    def test_inconsistent_descriptor_and_receipt_bounds(self):
        native, remote = collector.examples()
        desc = collector.descriptor(native, remote)
        desc["sources"][-1]["state"] = "unavailable"
        with self.assertRaisesRegex(ValueError, "availability"):
            list(observation.capture(collector.PI, exchange=lambda *args: desc))
        native["window"]["head"] = native["window"]["head"].rsplit(".", 1)[0] + ".8000000000000000"
        with self.assertRaisesRegex(ValueError, "native stream"):
            observation.check_page(native, collector.PI)
        remote["pico"]["head"] = "01." + "e" * 32 + "." + str(2**63)
        with self.assertRaisesRegex(ValueError, "store range"):
            observation.check_page(remote, collector.PI)

    def test_original_record_byte_limit(self):
        native, _ = collector.examples()
        raw = json.dumps(native).replace('"seq":', '"seq":' + " " * 16384, 1).encode()
        with self.assertRaisesRegex(ValueError, "record exceeds"):
            list(observation.pages(io.BytesIO(raw)))


@unittest.skipUnless(os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL")
class Foundation(unittest.TestCase):
    setUp = collector.PostgreSQL.setUp

    def count(self, name):
        return self.db.execute("SELECT count(*) FROM wsprry_history." + name).fetchone()[0]

    def test_identity_lifetimes_and_precision(self):
        native, remote = collector.examples()
        upper = str(2**64 - 1)
        for row in native["records"]:
            ctx = row.get("context") or row["terminal"]["context"]
            ctx["key"]["run"] = upper
            ctx["frequency"]["value"]["nhz"] = upper
            ctx["planned_start_utc_ns"]["value"] = upper
            ctx["correction"] = {"state": "unavailable", "reason": "not_captured"}
            if "terminal" in row:
                clocks = row["terminal"]["terminal_observed"]
                clocks["realtime"]["value"]["ns"] = "1"  # UTC jumped backwards.
                clocks["monotonic"]["value"]["ns"] = upper
        storage.ingest(self.db, collector.PI, [native, remote])
        self.assertEqual(self.count("completed"), 7)
        values = self.db.execute("""SELECT nominal_nhz, body#>>'{context,key,run}',
            body#>>'{context,planned_start_utc_ns,value}',body#>>'{terminal_observed,monotonic,value,ns}',
            body#>>'{terminal_observed,realtime,value,ns}' FROM wsprry_history.frequency_evidence
            JOIN wsprry_history.completed USING(frame_key,digest) WHERE backend IS NOT NULL""").fetchall()
        self.assertEqual(values, [(int(upper), upper, upper, upper, "1")] * 2)
        previous = native["records"][0]["process_boot"]
        reboot = json.loads(json.dumps(native).replace(previous, "4" * 32))
        original = remote["pico"]["head"].split(".")[1]
        reset = json.loads(json.dumps(remote).replace("01." + original, "01." + "8" * 32))
        storage.ingest(self.db, collector.PI, [reboot, reset, native, remote])
        self.assertEqual(self.count("completed"), 9)
        self.assertEqual(self.count("evidence_origin"), 14)
        with self.assertRaises(ValueError):
            storage.ingest(self.db, "8" * 32, [native])

    def test_finite_modes_and_legacy_exclusions(self):
        native, remote = collector.examples()
        row = native["records"][2]
        cursor = native["next"].rsplit(".", 1)[0] + ".0000000000000003"
        native.update(records=[row], next=cursor, more=True)
        c = row["terminal"]["context"]
        c.update(mode="dfcw", wspr={"state": "unavailable", "reason": "not_applicable"})
        c["frequency"]["value"]["meaning"] = "dfcw_dot"
        receipt = remote["pico"]["records"][1]
        remote["pico"].update(records=[receipt], next=receipt["position"])
        collector.receipt_page(remote["pico"])
        receipt["completion"].update(mode="qrss", frame=None)
        storage.ingest(self.db, collector.PI, [native, remote])
        self.assertEqual(self.count("completed"), 2)
        self.assertEqual(storage.report(self.db, collector.SLOT, 3, 5)["completed_frames"], 0)
        receipt["completion"]["start_monotonic_ns"] = str(2**64 - 1)
        with self.assertRaises(ValueError):
            storage.ingest(self.db, collector.PI, [remote])

    def test_station_revision_boundaries(self):
        def record(entry, rev, first, until, antenna, error=0, clock="utc", boot="", path="out"):
            self.db.execute(
                """INSERT INTO wsprry_history.station_revision
                (family,executor,path,entry_id,revision,clock,boot,first_ns,until_ns,uncertainty_ns,source,
                 antenna,hostname,callsign,site_locator) VALUES
                ('pi',%s,%s,%s,%s,%s,%s,%s,%s,%s,'operator record',%s,%s,'K1ABC','FN20')""",
                (
                    collector.PI,
                    path,
                    entry,
                    rev,
                    clock,
                    boot,
                    first,
                    until,
                    error,
                    antenna,
                    "host-" + entry,
                ),
            )

        def resolve(first, last, clock="utc", boot="", path="out"):
            return self.db.execute(
                """SELECT antenna,hostname FROM wsprry_history.station_at(
                'pi',%s,%s,%s,%s,%s,%s)""",
                (collector.PI, path, clock, boot, first, last),
            ).fetchall()

        record("wire-a", 1, 0, 100, "dipole")
        record("wire-b", 1, 100, None, "vertical")
        self.assertEqual(resolve(90, 99), [("dipole", "host-wire-a")])
        self.assertEqual(resolve(100, 120), [("vertical", "host-wire-b")])
        self.assertEqual(resolve(99, 100), [])
        record("wire-b", 2, 105, None, "vertical", 1)
        record("wire-b", 1, 100, None, "vertical")  # Older replay after correction.
        self.assertEqual(resolve(100, 103), [])
        self.assertEqual(resolve(105, 120), [])
        self.assertEqual(resolve(106, 120), [("vertical", "host-wire-b")])
        record("wire-b", 2, 150, None, "loop")
        self.assertEqual(resolve(110, 120), [])
        record("wire-b", 3, 100, None, "loop")
        self.assertEqual(resolve(110, 120), [("loop", "host-wire-b")])
        record("relay", 1, 10, None, "beam", clock="monotonic", boot="a" * 32)
        self.assertEqual(resolve(110, 120), [])
        self.assertEqual(resolve(10, 11, "monotonic", "a" * 32), [])
        record("relay", 1, 10, None, "beam", clock="monotonic", boot="a" * 32, path="aux")
        self.assertEqual(resolve(10, 11, "monotonic", "b" * 32, "aux"), [])
        self.assertEqual(resolve(10, 11, "monotonic", "a" * 32, "aux"), [("beam", "host-relay")])

    def test_atomic_populated_upgrade(self):
        # Replace only this test's disposable schema with the published baseline.
        db = self.db
        db.execute("DROP SCHEMA wsprry_history CASCADE")
        db.execute(Path(storage.__file__).with_name("schema.sql").read_text())
        native, remote = collector.examples()
        row = remote["pico"]["records"][1]
        body = row["completion"]
        key = storage.canonical(["pico", row["pico"], row["boot"], body["occurrence"]])
        receipt = storage.canonical(
            [row[k] for k in ("pi", "pico", "assignment", "epoch", "boot", "sequence")]
        )
        db.execute(
            "INSERT INTO wsprry_history.frame_evidence VALUES (%s,%s,%s,NULL,%s,3,true)",
            (key, storage.digest(body), json.dumps(body), collector.SLOT),
        )
        db.execute(
            "INSERT INTO wsprry_history.receipt VALUES (%s,%s,%s,%s)",
            (receipt, key, row["boot_generation"], row["position"]),
        )
        db.execute("""INSERT INTO wsprry_history.spot VALUES
            (18446744073709551615,0,3,'{"slot":0,"band":3}'), (1,120,3,'{"slot":120,"band":3}')""")
        db.execute("""INSERT INTO wsprry_history.fetch_window VALUES
            (0,3,'2025-01-02 UTC','2025-01-01 UTC','subsequent failure')""")
        with self.assertRaises(RuntimeError), db.transaction():
            storage.initialize(db)
            raise RuntimeError("interruption before commit")
        self.assertIsNone(db.execute("SELECT to_regclass('wsprry_history.schema_version')").fetchone()[0])
        for _ in range(2):
            storage.initialize(db)
            self.assertEqual(self.count("completed"), 1)
            self.assertEqual(self.count("publication_binding"), 1)
            self.assertEqual(self.count("evidence_origin"), 0)
            self.assertEqual(
                db.execute("""SELECT id,observed_at AT TIME ZONE 'UTC' FROM
                wsprry_history.spot_revision ORDER BY id""").fetchall(),
                [(1, None), (2**64 - 1, datetime(2025, 1, 1))],
            )
        storage.ingest(db, collector.PI, [native, remote])
        self.assertEqual(self.count("completed"), 7)

    def test_spot_revision_replay(self):
        row = collector.raw_spot(1, "PJ4/AA0NT", "")
        for rows in ([row], [row], [dict(row, snr=-21)], []):
            with patch.object(collector.feed, "urlopen", return_value=collector.response(rows)):
                storage.refresh(self.db, collector.SLOT, 3)
        self.assertEqual(self.count("spot_revision"), 2)
        self.assertEqual(self.count("spot"), 0)
        self.assertEqual(self.count("completed"), 0)

    def test_non_authoritative_inputs(self):
        native, _ = collector.examples()
        native["records"] = native["records"][:2]  # accepted and started
        native.update(next=native["next"].rsplit(".", 1)[0] + ".0000000000000002", more=True)
        storage.ingest(self.db, collector.PI, [native])
        self.assertEqual(self.count("completed"), 0)
        idle = dict(collector.descriptor(*collector.examples()), kind="snapshot", state="ready", process_boot="a"*32, active=[])
        for key in ("executor_id", "units", "framing", "limits"):
            idle.pop(key)
        observation.validate(idle, "snapshot")
        with self.assertRaises(ValueError):
            storage.ingest(self.db, collector.PI, [idle])
        self.assertEqual(self.count("completed"), 0)

    def test_physical_generation_agreement_across_collectors(self):
        _, remote = collector.examples()
        row = remote["pico"]["records"][1]
        remote["pico"].update(records=[row], next=row["position"])
        collector.receipt_page(remote["pico"])
        storage.ingest(self.db, collector.PI, [remote])
        row["pi"] = "9" * 32
        remote["pico"]["pi"] = row["pi"]
        storage.ingest(self.db, row["pi"], [remote])
        self.assertEqual(self.count("completed"), 1)
        row.update(pi="8" * 32, boot_generation="0" * 15 + "2")
        remote["pico"]["pi"] = row["pi"]
        storage.ingest(self.db, row["pi"], [remote])
        self.assertEqual(self.count("completed"), 0)
        self.assertEqual(self.count("frequency_evidence"), 0)
        self.assertEqual(self.count("evidence_origin"), 3)

    def test_gap_and_incomplete_frame_stay_health_evidence(self):
        _, remote = collector.examples()
        row = remote["pico"]["records"][1]
        del row["completion"]
        row.update(kind="gap", gap={"reason": "overflow", "missing_at_receipt": [["2", "1"]]})
        remote["pico"].update(records=[row], next=row["position"])
        collector.receipt_page(remote["pico"])
        with self.assertRaisesRegex(ValueError, "missing ranges"):
            storage.ingest(self.db, collector.PI, [remote])
        self.assertEqual(self.count("observation_notice"), 0)
        row["gap"]["missing_at_receipt"] = [["1", "2"]]
        storage.ingest(self.db, collector.PI, [remote])
        del row["gap"], row["boot_generation"]
        row.update(kind="incomplete_frame", coverage="unknown", position=row["position"][:-1] + "3")
        remote["pico"].update(next=row["position"])
        collector.receipt_page(remote["pico"])
        storage.ingest(self.db, collector.PI, [remote, remote])
        self.assertEqual(self.count("observation_notice"), 2)
        self.assertEqual(self.count("completed"), 0)
        self.assertEqual(self.count("frequency_evidence"), 0)
