"""Verify spot matching and collector metadata with Python 3.10+, C++20, and sibling Pi/Pico checkouts."""
import argparse
import copy
from retention_fixtures import captures as current_captures
import json
import subprocess
import tempfile
import unittest
from dataclasses import replace
from functools import cache
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from metadata_cases import PiMetadata, PicoMetadata, Station, captured_pairs, native_wiring_windows
from metadata_rules import Delivery, Mapping, Replay, Route
from usb_pps import PpsQualification, usb_pps_window
from wsprry_history.matching import NS, PERIOD, Frame, Spot, band, decide, identifiable, wspr_hash, pi_completions, pi_frames, pico_frames

HERE = Path(__file__).resolve().parent
WIDTH = 5 * NS  # Deliberately chosen fixture tolerance in nHz.
TIME = 1735689841 * NS
CENTER = 3570100 * NS


def align(frame):
    return replace(frame, time=TIME, center=CENTER)


def spot(frame, call, grid):
    return Spot(frame.time - NS, frame.center // NS, 1, band(frame.center), call, grid, frame.power)


def normalize_rx(row):
    # WSPR Live documents the date of its mode mapping transition, without an exact cutover time.
    verified_code = row["code"] if row["time"] >= 1673913600 else None  # 2023-01-17 UTC
    return Spot(row["time"] * NS, row["frequency"], verified_code, row["band"], row["tx_sign"],
                row["tx_loc"] or None, row["power"])


class Parity(unittest.TestCase):
    def expect(self, pool, report, state, *frames):
        self.assertEqual(decide(pool, report, WIDTH, self.call_hash), (state, {f.key for f in frames}))

    def test_scheduled_captures(self):
        for pair in (self.scheduled, self.remote[:2]):
            a, b = pair
            self.assertEqual((a.bits, b.bits), ("115d9ff043a67", "2540b8d13a19a"))
            self.assertEqual(b.time - a.time, PERIOD)
            first, second = spot(a, "PJ4/AA0NT", "RR99"), spot(b, "<PJ4/AA0NT>", "EM18IG")
            self.expect(pair, first, "matched", a)
            self.expect(pair, second, "matched", b)
            self.expect(pair, replace(second, slot=first.slot), "unmatched")
            self.expect([a], second, "unmatched")

    def assert_core_pair(self, ledger, source_frames, pair):
        # Match only the uncontradicted physical completions actually retained by replay.
        keys = {key for key, copies in ledger.frames.items() if len(copies) == 1}
        self.assertEqual(len(keys), 2)
        self.assertEqual(keys, {f.key for f in pair})
        pool = [f for f in source_frames if f.key in keys]
        a, b = pair
        first = spot(a, "PJ4/AA0NT", "RR99")
        second = spot(b, "<PJ4/AA0NT>", "EM18IG")
        self.expect(pool, first, "matched", a)
        self.expect(pool, second, "matched", b)
        self.expect(pool, replace(second, slot=first.slot), "unmatched")
        self.expect(pool, replace(first, call="UNHEARD"), "unmatched")

    def test_no_optional_metadata(self):
        for family, executions in captured_pairs(self.captures).items():
            with self.subTest(family=family):
                source = self.scheduled if family == "pi" else self.remote
                indexed = {f.key: f for f in source}
                pair = [indexed[e.key] for e in executions]
                ledger = Replay(NS)  # No wiring, instruments, clock mapping, or reporter.
                for frame in executions + executions[::-1]:
                    ledger.ingest(frame)
                for frame in executions:
                    self.assertTrue(all(r.value is None and not r.evidence
                                        for r in ledger.project(frame).values()))
                self.assertFalse(ledger.history)
                self.assert_core_pair(ledger, source, pair)

                station = Station(executions)
                enriched = station.replay(executions + station.base() + [station.delivery("switch", station.switch)])
                self.assertEqual([enriched.project(e)["path"].value for e in executions], ["vertical", "loop"])
                self.assert_core_pair(enriched, source, pair)

    def test_pi_fixed_antenna_uses_captured_clock_endpoints(self):
        page = self.captures["scheduled"]
        a, b = captured_pairs(self.captures)["pi"]
        # Explicit test assumption covering host clock and sampling error at each endpoint.
        # The captured resolution alone supplies no such guarantee.
        error_ns = 5000
        terminals = dict(pi_completions([page], software_fixture=True))
        admitted = int(terminals[a.key]["context"]["accepted_observed"]["realtime"]["value"]["ns"])
        finished = int(terminals[a.key]["terminal_observed"]["realtime"]["value"]["ns"])
        first, end = admitted - error_ns, finished + error_ns
        route = Route(a.key[:2], a.band, first, None, None, "dipole", None)
        wiring = Delivery(("operator", "wiring"), 1, end + NS, route)
        ledger = Replay(NS)
        for item in (b, a, b, wiring):
            ledger.ingest(item)
        for error, expected_paths in ((None, [None, None]), (error_ns, ["dipole", "dipole"])):
            for window in native_wiring_windows(page, error):
                ledger.ingest(Delivery(("native-read", window.key), 1, end + NS, window))
            self.assertEqual([ledger.project(f)["path"].value for f in (a, b)], expected_paths)
            self.assert_core_pair(ledger, self.scheduled, self.scheduled)
        for frame in (a, b):
            view = ledger.project(frame)
            self.assertEqual(set(view["path"].evidence), {(wiring.source_id, 1), (("native-read", frame.key), 1)})
            self.assertTrue(all(r.value is None for key, r in view.items() if key != "path"))

        # Wiring must cover both error margins, including the time before the start callback.
        for rev, (updated_route, expected) in enumerate((
                (replace(route, first=first + 1), [None, "dipole"]),
                (replace(route, until=end - 1), [None, None]),
                (replace(route, until=end), ["dipole", None])), start=2):
            ledger.ingest(replace(wiring, revision=rev, fact=updated_route))
            self.assertEqual([ledger.project(f)["path"].value for f in (a, b)], expected)
            self.assert_core_pair(ledger, self.scheduled, self.scheduled)

    def test_pi_wiring_window_clock_quality(self):
        page = copy.deepcopy(self.captures["scheduled"])
        (key, terminal), (_, other) = pi_completions([page], software_fixture=True)
        terminal["start_observed"] = {domain: {"state": "unavailable", "reason": "not_observed"}
                                      for domain in ("realtime", "monotonic")}
        original = list(native_wiring_windows(page, 5000))
        self.assertEqual([w.key for w in original], [key, self.scheduled[1].key])
        # Losing the callback and changing the planned slot cannot move the enclosure.
        self.assertEqual(original, list(native_wiring_windows(self.captures["scheduled"], 5000)))
        terminal["context"]["planned_start_utc_ns"] = other["context"]["planned_start_utc_ns"]
        self.assertEqual(original, list(native_wiring_windows(page, 5000)))

        admission = terminal["context"]["accepted_observed"]
        end = terminal["terminal_observed"]
        for name, field in (("admission", admission), ("terminal", end)):
            for domain in ("realtime", "monotonic"):
                with self.subTest(endpoint=name, domain=domain):
                    saved = field[domain]
                    field[domain] = {"state": "unavailable", "reason": "clock_unavailable"}
                    self.assertEqual(list(native_wiring_windows(page, 5000)), original[1:])
                    field[domain] = saved
        end["realtime"]["value"]["ns"] = str(int(end["realtime"]["value"]["ns"]) + NS)
        self.assertEqual(list(native_wiring_windows(page, 5000)), original[1:])

    def test_pico_fixed_antenna_needs_valid_boot_mapping(self):
        a, b = captured_pairs(self.captures)["pico"]
        indexed = {f.key: f for f in self.remote}
        pair = [indexed[a.key], indexed[b.key]]
        # Independent test clock model with 1 ms worst-case error across its validity interval.
        mapping = Mapping(a.boot, a.start_mono, b.end_mono + 1, 1735689602 * NS, 1000000)
        first = a.start_mono + mapping.utc_minus_mono - mapping.uncertainty
        route = Route(a.key[:2], a.band, first, None, None, "dipole", None)
        wiring = Delivery(("operator", "wiring"), 1, b.planned + 86400 * NS, route)
        for name, model, expected in (
                ("bare receipt", None, [None, None]),
                ("other boot", replace(mapping, boot=(*b.boot[:2], "other-boot")), [None, None]),
                ("other executor", replace(mapping, boot=("pico", "other-device", b.boot[2])), [None, None]),
                ("expires at first terminal", replace(mapping, last_mono=a.end_mono), [None, None]),
                ("invalid uncertainty", replace(mapping, uncertainty=-1), [None, None]),
                ("first frame only", replace(mapping, last_mono=b.start_mono), ["dipole", None]),
                ("both frames", mapping, ["dipole", "dipole"])):
            with self.subTest(model=name):
                ledger = Replay(NS)
                for item in (wiring, b, a, b):
                    ledger.ingest(item)
                if model is not None:
                    ledger.ingest(Delivery(("clock", "anchor"), 1, wiring.received, model))
                self.assertEqual([ledger.project(f)["path"].value for f in (a, b)], expected)
                self.assert_core_pair(ledger, self.remote, pair)
                if model == mapping:
                    for frame in (a, b):
                        self.assertEqual(set(ledger.project(frame)["path"].evidence),
                                         {(wiring.source_id, 1), (("clock", "anchor"), 1)})
                    # The corrected wiring time clips frame one's uncertainty margin.
                    ledger.ingest(replace(wiring, revision=2, fact=replace(route, first=first + 1)))
                    self.assertEqual([ledger.project(f)["path"].value for f in (a, b)], [None, "dipole"])
                    self.assert_core_pair(ledger, self.remote, pair)

    def test_retained_usb_pps_fixed_antenna(self):
        a, b = captured_pairs(self.captures)["pico"]
        indexed = {f.key: f for f in self.remote}
        pair = [indexed[a.key], indexed[b.key]]
        # Synthetic retained journal rows in the actual importer/firmware format.
        # The first pulse is before a's launch; the last pulse is after its terminal.
        epoch = 1735689600 * NS
        error = 100000
        seconds = range(a.start_mono // NS - 1, a.end_mono // NS + 2)
        collector = self.captures["pico"]["records"][0]["pi"]
        q = PpsQualification("receiver-calibration-1", collector, "bench", a.boot,
                             seconds.start * NS - NS, seconds.stop * NS, error)
        rows = []
        for second in seconds:
            raw = second * NS
            body = f"seq={second} raw_ns={raw} utc_ns={epoch + raw} admitted=1 nominal_nhz=0"
            rows.append({"_SYSTEMD_UNIT": "wsprrypi.service", "SYSLOG_IDENTIFIER": "wsprrypico",
                         "WSPRRY_LOG_SCHEMA": "wsprry-log/1", "WSPRRY_INGRESS": "usb",
                         "WSPRRY_ORIGIN_KIND": "pico", "WSPRRY_PROFILE_ID": q.profile,
                         "WSPRRY_COLLECTOR_ID": collector, "WSPRRY_ORIGIN_ID": a.key[1],
                         "WSPRRY_ORIGIN_BOOT": a.key[2], "WSPRRY_EVENT": "GPS_PPS", "PRIORITY": "7",
                         "WSPRRY_ORIGIN_SEQUENCE": str(second * 2), "WSPRRY_DROPPED": "0",
                         "WSPRRY_ORIGIN_UTC_NS": "", "WSPRRY_ORIGIN_MONOTONIC_NS": str(raw + NS // 2),
                         "WSPRRY_RECEIPT_US": str((epoch + raw + 24 * 3600 * NS) // 1000), "MESSAGE": body})

        first = epoch + seconds.start * NS - error
        last = epoch + (seconds.stop - 1) * NS + error
        route = Route(a.key[:2], a.band, first, last, None, "vertical", None)
        wiring = Delivery(("operator", "wiring"), 1, last, route)
        ledger = Replay(NS)
        for item in (a, b, a, wiring):
            ledger.ingest(item)
        self.assertIsNone(ledger.project(a)["path"].value)
        self.assertIsNone(usb_pps_window(b, rows, q))
        window = usb_pps_window(a, rows, q)
        self.assertEqual(window.value, (first, last))
        self.assertEqual(window.provenance, (q, tuple(second * 2 for second in seconds)))
        self.assertEqual(usb_pps_window(a, rows[::-1] + rows, q), window)
        ledger.ingest(Delivery(("usb-pps", a.key), 1, last + NS, window))
        self.assertEqual(ledger.project(a)["path"].value, "vertical")
        self.assertIsNone(ledger.project(b)["path"].value)
        for field in ("utc", "rf", "temperature", "launch_offset_ns"):
            self.assertIsNone(ledger.project(a)[field].value)
        self.assert_core_pair(ledger, self.remote, pair)
        ledger.ingest(replace(wiring, revision=2, fact=replace(route, until=last - 1)))
        self.assertIsNone(ledger.project(a)["path"].value)
        self.assert_core_pair(ledger, self.remote, pair)

        for name, evidence, qualification in (
                ("no qualification", rows, None),
                ("wrong device", rows, replace(q, boot=("pico", "other", a.key[2]))),
                ("wrong boot", [dict(r, WSPRRY_ORIGIN_BOOT="other") for r in rows], q),
                ("wrong collector", rows, replace(q, collector="other")),
                ("UDP", [dict(r, WSPRRY_INGRESS="udp") for r in rows], q),
                ("count diagnostics", [dict(r, WSPRRY_EVENT="GPS_COUNT") for r in rows], q),
                ("no leading pulse", rows[1:], q), ("no trailing pulse", rows[:-1], q),
                ("qualification expires", rows, replace(q, until_raw=(seconds.stop - 1) * NS)),
                ("missing pulse", rows[:4] + rows[5:], q),
                ("UTC discontinuity", rows[:-1] + [dict(rows[-1], MESSAGE=rows[-1]["MESSAGE"].replace(
                    f"utc_ns={last-error}", f"utc_ns={last-error+NS}"))], q),
                ("drop", rows[:-1] + [dict(rows[-1], WSPRRY_DROPPED="1")], q),
                ("not admitted", [dict(r, MESSAGE=r["MESSAGE"].replace("admitted=1", "admitted=0")) for r in rows], q),
                ("conflicting copy", rows + [dict(rows[0], MESSAGE=rows[0]["MESSAGE"].replace("admitted=1", "admitted=0"))], q)):
            with self.subTest(evidence=name):
                self.assertIsNone(usb_pps_window(a, evidence, qualification))

    def test_same_projection(self):
        for native, remote in zip(*self.samples):
            self.assertEqual(native, replace(remote, key=native.key))
        reverse = next(f for f in self.native if f.key[-2] == "3")
        self.expect([align(reverse)], spot(self.samples[0][1], "AA0NT/Q", None), "matched", reverse)

    def test_calls_grids_timing_and_frequency(self):
        for one, two, three in self.samples:
            ordinary = spot(one, "AA0NT", "EM18")
            alias = spot(two, "AA0NT/00", "RR99")
            hashed = spot(three, "<AA0NT>", "EM18IG")
            for frame, report in ((one, ordinary), (one, replace(ordinary, grid="EM18XX")),
                                  (one, replace(ordinary, freq=ordinary.freq + 5)), (two, alias),
                                  (two, replace(alias, call="AA0NT/Q", grid=None)),
                                  (three, hashed), (three, replace(hashed, call="<aa0nt>", grid="em18ig")),
                                  (three, replace(hashed, call="<...>", raw_hash=19169))):
                with self.subTest(frame=frame.key, report=report):
                    self.expect([frame], report, "matched", frame)
            for field, value in (("grid", "FN20"), ("grid", "EM18ZX"), ("grid", "EM18XXX"),
                                 ("grid", "EM1"), ("grid", 4), ("code", True), ("code", 3), ("code", None), ("band", 14),
                                 ("slot", ordinary.slot + PERIOD), ("power", 27), ("freq", ordinary.freq + 6)):
                self.expect([one], replace(ordinary, **{field: value}), "unmatched")
            for spelling in ("<AA0NT", "AA0NT>", "<<AA0NT>>", "AA<>0NT", "<...>", "<W1XYZ>", "<K0KLJ>"):
                self.expect([three], replace(hashed, call=spelling), "unmatched")
            self.expect([three], replace(hashed, raw_hash=19170), "unmatched")
            self.expect([three], replace(hashed, grid="EM18IH"), "unmatched")
            self.expect([two], replace(alias, call="AA0NT/01"), "unmatched")
            self.expect([replace(one, time=one.time + NS)], replace(ordinary, slot=ordinary.slot + NS), "unmatched")
            self.expect([one, three], ordinary, "ambiguous", one, three)
            self.expect([], ordinary, "unmatched")

    def test_information_words_against_both_encoders(self):
        for vector in self.vectors:
            call, grid, power, bits = vector.split()
            kind = 3 if call.startswith("<") else 2 if "/" in call else 1
            name = call[1:-1] if kind == 3 else None
            frame = Frame(("sample",), TIME, CENTER, kind, frozenset() if name else frozenset([call]),
                          None if kind == 2 else grid, wspr_hash(name) if name else None, int(power), bits, name)
            with self.subTest(vector=vector):
                self.assertTrue(identifiable(frame, wspr_hash))
                self.assertFalse(identifiable(replace(frame, bits=f"{int(bits,16) ^ 1:013x}"), wspr_hash))

    def test_conflicting_copies_do_not_hide_an_independent_frame(self):
        pi, pico = (frames[1] for frames in self.samples)
        bad_copy = replace(pi, center=pi.center + 20 * NS)
        for frames in ([pi, bad_copy, pico], [pico, bad_copy, pi]):
            self.expect(frames, spot(pi, "AA0NT/00", None), "matched", pico)

    def test_collision_and_ties(self):
        self.assertEqual(self.call_hash("AA0NT"), self.call_hash("K0KLJ"))
        for a, b in (self.samples, self.samples[::-1]):
            one, two, three = a
            for f, g, name, grid in zip(a, b, ("AA0NT", "AA0NT/00", "<AA0NT>"), ("EM18", None, "EM18IG")):
                self.expect([f, g], spot(f, name, grid), "ambiguous", f, g)
            self.assertEqual((three.hash, three.bits), (19169, "2540b8d25709a"))
            rival = replace(b[2], hash_input="K0KLJ", center=b[2].center + 2 * NS)
            s = spot(three, "<AA0NT>", "EM18IG")
            for text, raw in (("<AA0NT>", None), ("<K0KLJ>", None), ("<...>", 19169)):
                self.expect([rival, three], replace(s, call=text, raw_hash=raw), "ambiguous", rival, three)
            # Independent Pico reference vector for K0KLJ, EM18IH, 37 dBm.
            different = replace(rival, grid="EM18IH", bits="2540b93e5709a")
            self.expect([three, different], s, "matched", three)
            self.expect([three, different], replace(s, grid="EM18"), "ambiguous", three, different)

    def test_missing_evidence_and_native_trust(self):
        page = copy.deepcopy(self.captures["scheduled"])
        terminal = next(r for r in page["records"] if "terminal" in r)
        context = terminal["terminal"]["context"]
        page["records"] = [terminal]
        self.assertEqual(pi_frames([page]), [])
        context.update(backend="si5351", trust="local_execution_owner")
        self.assertEqual(len(pi_frames([page])), 1)
        context["planned_start_utc_ns"] = {"state": "unavailable", "reason": "not_captured"}
        self.assertEqual(pi_frames([page]), [])
        conflict = copy.deepcopy(self.captures["scheduled"]["records"][2])
        conflict["terminal"]["outcome"] = "conflict"
        later = dict(self.captures["scheduled"], records=[conflict])
        self.assertEqual(pi_frames([self.captures["scheduled"], later], software_fixture=True), self.scheduled[1:])

    def test_durable_replay_and_late_conflicts(self):
        page = self.captures["pico"]
        receipt = page["records"][1]
        frame = self.remote[0]
        report = spot(frame, "PJ4/AA0NT", None)
        another = dict(receipt, pi="9" * 32, sequence="49")
        duplicate = dict(page, records=[another])
        self.expect(pico_frames([page, duplicate]), report, "matched", frame)
        conflict = dict(receipt, kind="completion_conflict")
        del conflict["completion"]
        late = dict(page, records=[conflict])
        for pages in ([page, duplicate, late], [late, duplicate, page]):
            self.expect(pico_frames(pages), report, "unmatched")
        reused = dict(receipt, completion=dict(receipt["completion"], occurrence="999"))
        reused_page = dict(page, records=[reused])
        for pages in ([page, reused_page], [reused_page, page]):
            self.expect(pico_frames(pages), report, "unmatched")
        self.expect([frame, replace(frame, center=frame.center + 20 * NS)], report, "unmatched")
        missing = dict(receipt, completion=dict(receipt["completion"], frame=None))
        self.expect(pico_frames([dict(page, records=[missing])]), report, "unmatched")

    def test_source_query_and_spot_replay(self):
        row = dict(id=101, rx_sign="RX1", time=TIME // NS - 1, band=3, code=1, frequency=3570100,
                   tx_sign="AA0NT/00", tx_loc="RR99", power=37)
        rows = [row, dict(row, id=102, rx_sign="RX2"), row, dict(row, id=103, tx_sign="UNHEARD"),
                dict(row, id=104, tx_sign="<...>")]
        # The fetch includes every spelling in this bounded time/band window.
        retrieved = [r for r in rows if r["time"] == TIME // NS - 1 and r["band"] == 3]
        for frames in self.samples:
            ledger = {r["id"]: decide(frames, normalize_rx(r), WIDTH, self.call_hash) for r in retrieved}
            self.assertEqual(ledger, {101: ("matched", {frames[1].key}), 102: ("matched", {frames[1].key}),
                                      103: ("unmatched", set()), 104: ("unmatched", set())})
            historical = normalize_rx(dict(row, time=1609459200))
            self.expect([replace(frames[1], time=historical.slot + NS)], historical, "unmatched")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    siblings = HERE.parents[2]
    parser.add_argument("--pi", type=Path, default=siblings / "WsprryPi")
    parser.add_argument("--pico", type=Path, default=siblings / "WsprryPico")
    args = parser.parse_args()
    contract = Path("docs/development/history-observation/contract-1.schema.json")
    bundled = HERE.parents[1] / "wsprry_history" / contract.name
    if json.loads(bundled.read_bytes()) != json.loads((args.pi / contract).read_bytes()):
        raise SystemExit("collector major-1 schema differs from the selected Pi")
    ref = args.pi / "src/WSPR-Reference/src/wspr"
    pico = args.pico / "src"
    with tempfile.TemporaryDirectory() as work:
        encoder = Path(work) / "encoder"
        subprocess.run(["c++", "-std=c++20", "-O2", "-I", pico, "-I", ref, HERE / "encoder.cpp",
                        pico / "encoding/wspr.cpp", pico / "encoding/wspr_plan.cpp", ref / "wspr_ref_encoder.cpp",
                        "-o", encoder], check=True)
        Parity.vectors = subprocess.check_output([encoder], text=True).splitlines()
        Parity.call_hash = staticmethod(cache(lambda call: int(subprocess.check_output([encoder, call]))))
        Parity.captures = current_captures()
        Parity.native = pi_frames(Parity.captures["native"], software_fixture=True)
        Parity.scheduled = pi_frames([Parity.captures["scheduled"]], software_fixture=True)
        Parity.remote = pico_frames([Parity.captures["pico"]])
        bits = ["115d9ff30c465", "115d9ff353d67", "2540b8d25709a"]
        Parity.samples = [[align(next(f for f in frames if f.bits == value)) for value in bits]
                          for frames in (Parity.native, Parity.remote)]
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Parity)
        for cases in (PiMetadata, PicoMetadata):
            suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(cases))
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
