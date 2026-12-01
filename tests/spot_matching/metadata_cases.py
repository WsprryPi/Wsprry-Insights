"""Run each collector-side metadata case on the stored native Pi and read_pico pairs."""
from retention_fixtures import captures as current_captures
import json
import unittest
from dataclasses import replace
from pathlib import Path

from device_evidence import (NativeJournalSession, gpio_clock_parent, pico_context, preceding_usb_count,
                             prepared_gps_correction, selector_command)
from metadata_rules import Bound, Delivery, Instrument, Mapping, Replay, Route, Sample, Transition, Execution
from wsprry_history.matching import NS, band, known, pi_completions, pico_completions


def captured_pairs(captures=None):
    if captures is None:
        captures = current_captures()
    pi = []
    for key, t in pi_completions([captures["scheduled"]], software_fixture=True):
        clocks = [known(t.get(name) or {}, "monotonic") for name in ("start_observed", "terminal_observed")]
        start, end = (int(clock["ns"]) if clock else None for clock in clocks)
        admission = known(t["context"]["accepted_observed"], "monotonic")
        frequency = known(t["context"], "frequency")
        planned = known(t["context"], "planned_start_utc_ns")
        pi.append(Execution(key, band(int(frequency["nhz"])) if frequency else None,
                            int(planned) if planned is not None else None, start, end, json.dumps(t, sort_keys=True),
                            int(admission["ns"]) if admission else None))

    pico = []
    for key, c in pico_completions([captures["pico"]]):
        w = c["frame"]
        if w["count"] == 2:
            start, end = (int(c[name]) if c.get(name) is not None else None
                          for name in ("start_monotonic_ns", "end_monotonic_ns"))
            pico.append(Execution(key, band(int(w["nominal_center_nhz"])), int(c["planned_start_utc_ns"]),
                                  start, end, json.dumps(c, sort_keys=True)))
    return {"pi": pi, "pico": pico}


def native_wiring_windows(page, error_ns):
    """Enclose each native execution when the host UTC error is bounded for this capture."""
    if type(error_ns) is not int or error_ns < 0:
        return
    for key, terminal in pi_completions([page], software_fixture=True):
        admitted = terminal["context"]["accepted_observed"]
        finished = terminal["terminal_observed"]
        clocks = [known(event, clock) for event in (admitted, finished) for clock in ("realtime", "monotonic")]
        if any(reading is None for reading in clocks):
            continue
        first, mono_first, end, mono_end = (int(reading["ns"]) for reading in clocks)
        utc_elapsed, mono_elapsed = end - first, mono_end - mono_first
        # In this software capture the monotonic clock measures elapsed time. Reject
        # clock steps inconsistent with the independently assumed endpoint error.
        if min(utc_elapsed, mono_elapsed) <= 0 or abs(utc_elapsed - mono_elapsed) > 2 * error_ns:
            continue
        yield Bound(key, "execution_window_utc", (first - error_ns, end + error_ns), "observed")


class Station:
    """Synthetic clock mapping, wiring and instrument evidence around actual software event times."""
    def __init__(self, pair):
        self.a, self.b = pair
        a, b = pair
        self.executor = a.key[:2]
        self.offset = a.planned + 1000 - a.start_mono
        self.start, self.stop = a.start_mono + self.offset, a.end_mono + self.offset
        self.next = b.start_mono + self.offset
        self.until = b.end_mono + self.offset + NS
        self.mapping = Mapping(a.boot, a.start_mono - 1, b.end_mono + 1, self.offset, 10)
        self.route = Route(self.executor, a.band, self.start - NS, self.until,
                           "shared LPF", None, "GPIO17", (("high", "vertical"), ("low", "loop")))
        self.initial = Transition(a.boot, "GPIO17", self.start - NS, self.until, "high", "command")
        self.switch = replace(self.initial, at=(self.stop + self.next) // 2, value="low", provenance="readback")
        self.instruments = (
            Instrument(("station", "therm"), self.executor, "oscillator", "temperature", "°C", self.start - 10*NS, None),
            Instrument(("station", "cpu"), self.executor, "processor", "temperature", "°C", self.start - 10*NS, None),
            Instrument(("station", "meter"), self.executor, "vertical", "forward", "W", self.start - 10*NS, None),
            Instrument(("station", "return"), self.executor, "vertical", "reflected", "W", self.start - 10*NS, None),
            Instrument(("station", "other-port"), self.executor, "loop", "forward", "W", self.start - 10*NS, None),
        )

    def delivery(self, name, fact, revision=1, received=None):
        return Delivery(("station-observer", name), revision, received if received is not None else self.until, fact)

    def base(self):
        return [self.delivery("clock-map", self.mapping), self.delivery("wiring", self.route),
                self.delivery("initial", self.initial)]

    def replay(self, items):
        ledger = Replay(NS)  # One second is a test freshness window.
        for instrument in self.instruments:
            ledger.ingest(self.delivery("instrument-" + instrument.sensor[1], instrument))
        for item in items:
            ledger.ingest(item)
        return ledger


class MetadataCases:
    def setUp(self):
        pair = captured_pairs()[self.producer]
        self.assertEqual(len(pair), 2)
        self.s = Station(pair)

    def test_completed_selector_and_dated_collector_wiring(self):
        a, b = self.s.a, self.s.b
        pi = self.producer == "pi"
        channel = "GPIO17" if pi else "filter_id"
        levels = (("low", "loop"), ("high", "dipole")) if pi else (("2", "loop"), ("5", "dipole"))

        def with_selector(frame, selector):
            body = json.loads(frame.completion_body)
            scope = body if pi else body["frame"]
            if selector is None:
                scope.pop("selector", None)
            else:
                scope["selector"] = selector
            return replace(frame, completion_body=json.dumps(body, sort_keys=True))

        if pi:
            a = with_selector(a, {"state": "selected", "gpio": 17, "high": False})
            b = with_selector(b, {"state": "selected", "gpio": 17, "high": True})
        # The Pico examples come straight from durable receipt and read_pico replay.
        self.assertEqual([f.selector_position() for f in (a, b)], [(channel, level) for level, _ in levels])
        if not pi:
            for pattern in (0, 2, 255):
                i2c = with_selector(a, {"state": "selected", "i2c_pattern": pattern})
                self.assertEqual(i2c.selector_position(), ("i2c_pattern", str(pattern)))
        first = a.admitted_mono if pi else a.start_mono
        route = replace(self.s.route, selector=channel, levels=levels, clock=a.boot, first=first, until=b.end_mono+1)
        ledger = self.s.replay((a, b, a))
        self.assertIsNone(ledger.project(a)["selected_path"].value)
        ledger.ingest(self.s.delivery("wiring", route))
        self.assertEqual([ledger.project(f)["selected_path"].value for f in (a, b)], ["loop", "dipole"])
        self.assertIsNone(ledger.project(a)["path"].value)  # Physical relay position requires independent evidence.
        for selector in ({"state": "unknown"}, {"state": "none"}, None):
            old = with_selector(b, selector)
            other = self.s.replay([old, self.s.delivery("wiring", route)])
            self.assertIsNone(other.project(old)["selected_path"].value)
        ledger.ingest(self.s.delivery("wiring", replace(route, first=first+1), 2))
        self.assertIsNone(ledger.project(a)["selected_path"].value)
        ledger.ingest(self.s.delivery("wiring", replace(route, levels=levels+(levels[1],)), 3))
        self.assertIsNone(ledger.project(b)["selected_path"].value)
        self.assertEqual(len(ledger.frames), 2)

        mapping = replace(self.s.mapping, first_mono=first-1)
        utc_wiring = replace(route, clock=None, first=first+mapping.utc_minus_mono-mapping.uncertainty,
                             until=b.end_mono+mapping.utc_minus_mono+mapping.uncertainty)
        ledger = self.s.replay([a, self.s.delivery("wiring", utc_wiring)])
        self.assertIsNone(ledger.project(a)["selected_path"].value)
        ledger.ingest(self.s.delivery("clock", mapping))
        self.assertEqual(ledger.project(a)["selected_path"].value, "loop")
        ledger.ingest(self.s.delivery("wiring", replace(utc_wiring, first=utc_wiring.first+1), 2))
        self.assertIsNone(ledger.project(a)["selected_path"].value)

    def test_same_device_monotonic_joins_before_clock_qualification(self):
        s = self.s
        a, b = s.a, s.b
        boot = a.boot
        first = a.admitted_mono if self.producer == "pi" else a.start_mono
        second = b.admitted_mono if self.producer == "pi" else b.start_mono
        end = b.end_mono + NS
        route = replace(s.route, first=first - NS, until=end, clock=boot)
        initial = replace(s.initial, at=first - NS, until=end, clock=boot)
        change = replace(initial, at=(a.end_mono + second) // 2, value="low", provenance="readback")
        reference = replace(initial, channel="rf", value="internal")
        external = replace(change, channel="rf", value="external", provenance="reference monitor")
        sensor = Instrument(("bench", "osc"), a.key[:2], "oscillator", "temperature", "°C", first - NS, end, clock=boot)
        sample = Sample(sensor.sensor, first - 100, first - 100, 25, clock=boot)
        recent = replace(sample, start=second - 100, end=second - 100, value=26)
        facts = [s.delivery(str(i), x) for i, x in enumerate((route, initial, change, reference, external,
                                                               sensor, sample, recent))]
        ledger = Replay(NS)
        for item in [a, b] + facts[::-1]:
            ledger.ingest(item)
        before = [ledger.project(frame) for frame in (a, b)]
        self.assertEqual([r["path"].value for r in before], ["vertical", "loop"])
        self.assertEqual([r["rf"].value.value for r in before], ["internal", "external"])
        self.assertEqual([r["temperature"].value for r in before], [25, 26])
        self.assertIn((facts[1].source_id, 1), before[0]["path"].evidence)
        self.assertIn((facts[2].source_id, 1), before[1]["path"].evidence)
        self.assertEqual((initial.provenance, change.provenance), ("command", "readback"))
        # The selector command preceded admission, but its settling window straddles it.
        unsettled = Replay(NS)
        for item in (a, facts[0], s.delivery("selector", replace(initial, at=first - 5, uncertainty=10))):
            unsettled.ingest(item)
        self.assertIsNone(unsettled.project(a)["path"].value)
        self.assertEqual(before[1]["rf"].value.at, change.at)
        self.assertIsNone(before[1]["launch_offset_ns"].value)
        ledger.ingest(s.delivery("late clock", s.mapping))
        after = [ledger.project(frame) for frame in (a, b)]
        for old, new in zip(before, after):
            for field in ("path", "rf", "temperature"):
                self.assertEqual(old[field], new[field])
            self.assertIsNotNone(new["launch_offset_ns"].value)
        # Foreign-clock ticks can have identical numeric values on another boot or device.
        for clock in ((*boot[:2], "other boot"), ("pc", "switch PC", boot[2]), None):
            foreign = Replay(NS)
            for item in [a] + [replace(x, fact=replace(x.fact, clock=clock)) for x in facts]:
                foreign.ingest(item)
            for field in ("path", "rf", "temperature"):
                self.assertIsNone(foreign.project(a)[field].value)
        ledger.ingest(s.delivery("disputed clock", replace(s.mapping, utc_minus_mono=s.offset + NS)))
        disputed = ledger.project(a)
        self.assertIsNone(disputed["launch_offset_ns"].value)
        for field in ("path", "rf", "temperature"):
            self.assertEqual(disputed[field], before[0][field])
        ledger.ingest(s.delivery("1", replace(initial, until=a.end_mono - 1), 2))
        ledger.ingest(s.delivery("4", replace(external, at=second + 1), 2))
        ledger.ingest(s.delivery("6", replace(sample, start=first-2*NS, end=first-2*NS), 2))
        ledger.ingest(s.delivery("5", replace(sensor, first=first-3*NS), 2))
        self.assertIsNone(ledger.project(a)["path"].value)
        self.assertIsNone(ledger.project(b)["rf"].value)
        self.assertEqual(ledger.project(a)["temperature"].reason, "stale")

    def test_late_correction_replay_and_restart(self):
        s = self.s
        # Initially the switch appears after both frames. The corrected observation moves it into the gap.
        old = s.delivery("switch", replace(s.switch, at=s.until - 100))
        corrected = s.delivery("switch", s.switch, 2, s.until + NS)
        frames = [s.a, s.b]
        facts = s.base() + [old]
        ledger = s.replay(frames)
        self.assertIsNone(ledger.project(s.a)["path"].value)
        for row in facts:
            ledger.ingest(row)
        self.assertEqual([ledger.project(f)["path"].value for f in frames], ["vertical", "vertical"])
        ledger.ingest(corrected)
        expected = [ledger.project(f) for f in frames]
        self.assertEqual([r["path"].value for r in expected], ["vertical", "loop"])
        self.assertIn((corrected.source_id, 2), expected[1]["path"].evidence)
        self.assertEqual(expected[0]["filter"].value, expected[1]["filter"].value)
        for stream in (facts + [corrected] + frames, [corrected] + frames[::-1] + facts[::-1]):
            restored = s.replay(stream + [old, replace(corrected, received=s.until + 9 * NS)] + frames)
            self.assertEqual(set(restored.frames), {s.a.key, s.b.key})
            self.assertEqual([restored.project(f) for f in frames], expected)
            self.assertEqual(set(restored.history[old.source_id]), {1, 2})
            self.assertEqual(restored.received[corrected.source_id, 2], {s.until + NS, s.until + 9 * NS})
        self.assertEqual(s.replay(facts).frames, {})
        ledger.ingest(s.delivery("switch", replace(s.switch, at=s.next + 100), 3))
        self.assertEqual(ledger.project(s.b)["path"].reason, "transition during or uncertain at frame")
        self.assertEqual(ledger.project(s.a), expected[0])
        self.assertEqual(len(ledger.frames), 2)

    def test_frame_keyed_path_and_provenance(self):
        s = self.s
        direct = Bound(s.b.key, "path", "loop", "whole_frame")
        foreign = replace(direct, key=(*s.a.key[:2], "other boot", *s.a.key[3:]))
        facts = [s.a, s.b, s.delivery("observer-readback", direct), s.delivery("other", foreign)]
        replay = s.replay(facts)
        self.assertEqual(replay.project(s.b)["path"].value, "loop")
        self.assertIsNone(replay.project(s.a)["path"].value)
        for event in s.base():
            replay.ingest(event)
        self.assertEqual(replay.project(s.b)["path"].reason, "contradictory path evidence")
        flip = s.delivery("switch", s.switch)
        replay.ingest(flip)
        path = replay.project(s.b)["path"]
        self.assertEqual(path.value, "loop")
        self.assertIn((flip.source_id, 1), path.evidence)
        self.assertIn((("station-observer", "observer-readback"), 1), path.evidence)
        self.assertEqual(s.initial.provenance, "command")
        self.assertEqual(next(iter(replay.history[flip.source_id][1])).provenance, "readback")

    def test_path_gaps_conflicts_and_boundaries(self):
        s = self.s
        base = s.base()
        for extra, why in (
            ([s.delivery("switch", replace(s.switch, at=s.start + 100))], "transition during or uncertain at frame"),
            ([s.delivery("switch", replace(s.switch, at=s.start - 15, uncertainty=20))], "transition during or uncertain at frame"),
            ([s.delivery("initial", replace(s.initial, until=s.stop - 1), 2)], "coverage gap"),
            ([s.delivery("initial", replace(s.initial, value="disconnected"), 2)], "unmapped selector level"),
            ([s.delivery("other", replace(s.initial, value="low"))], "ambiguous"),
            ([s.delivery("other wiring", replace(s.route, fixed_path="loop"))], "ambiguous"),
        ):
            view = s.replay([s.a] + base + extra).project(s.a)
            self.assertEqual((view["path"].value, view["path"].reason), (None, why))
        missing_switch = s.replay([s.a] + base[:2]).project(s.a)
        self.assertEqual(missing_switch["filter"].value, "shared LPF")
        self.assertIsNone(missing_switch["path"].value)
        fixed = s.delivery("wiring", replace(s.route, fixed_path="beam", selector=None), 2)
        self.assertEqual(s.replay([s.a] + base[:2] + [fixed]).project(s.a)["path"].value, "beam")
        for route in (replace(s.route, executor=(self.producer, "another rig")), replace(s.route, band=-1)):
            self.assertIsNone(s.replay([s.a] + base + [s.delivery("wiring", route, 2)]).project(s.a)["filter"].value)

    def test_clock_and_rf_reference_are_independent(self):
        s = self.s
        utc = replace(s.initial, channel="utc", value="PPS locked")
        holdover = replace(s.switch, channel="utc", value="holdover")
        rf = replace(s.initial, channel="rf", value="external 10 MHz locked")
        applied = Bound(s.b.key, "correction_ppb", -37, "applied")
        arm = Bound(s.a.key, "uncertainty_ns", 200, "arm")
        refs = [s.delivery(str(i), fact) for i, fact in enumerate((utc, holdover, rf, applied, arm))]
        ledger = s.replay(s.base() + refs + [s.a, s.b])
        a, b = ledger.project(s.a), ledger.project(s.b)
        self.assertEqual((a["utc"].value.value, b["utc"].value.value), ("PPS locked", "holdover"))
        self.assertEqual(a["rf"], b["rf"])
        self.assertEqual(b["rf"].value.value, "external 10 MHz locked")
        self.assertEqual((a["correction_ppb"].value, b["correction_ppb"].value), (None, -37))
        self.assertEqual(a["launch_offset_ns"].value, (1000, 10))
        self.assertEqual(b["launch_offset_ns"].value, (s.next - s.b.planned, 10))
        near = replace(holdover, at=s.next, uncertainty=100)
        uncertain = s.replay([s.b] + s.base() + refs + [s.delivery("1", near, 2)]).project(s.b)
        self.assertIsNone(uncertain["utc"].value)
        self.assertEqual(uncertain["rf"], b["rf"])
        for mapping in (replace(s.mapping, boot=(*s.a.boot[:2], "different boot")),
                        replace(s.mapping, last_mono=s.a.start_mono)):
            view = s.replay([s.a, s.delivery("map", mapping)] + refs).project(s.a)
            self.assertEqual(view["arm_uncertainty_ns"].value, 200)
            self.assertIsNone(view["launch_offset_ns"].value)
        missing = replace(s.a, start_mono=None)
        self.assertIsNone(s.replay([missing] + s.base() + refs).project(missing)["launch_offset_ns"].value)

    def test_sensor_acquisition_time_and_rf_interval(self):
        s = self.s
        base = s.base() + [s.a, s.b]
        stale = Sample(("station", "therm"), s.start - 2*NS, s.start - 2*NS, 23)
        extras = [replace(stale, sensor=("station", "cpu"), end=s.start - 100, start=s.start - 100),
                  replace(stale, end=s.start + 100, start=s.start + 100)]
        temp = s.replay(base + [s.delivery(str(i), x) for i, x in enumerate([stale] + extras)])
        r = temp.project(s.a)["temperature"]
        self.assertEqual((r.value, r.reason, r.age_ns), (None, "stale", 2*NS))
        fresh = Sample(("station", "therm"), s.start - 1000, s.start - 1000, 27)
        temp.ingest(s.delivery("late therm", fresh, received=s.until + 60*NS))
        r = temp.project(s.a)["temperature"]
        self.assertEqual((r.value, r.age_ns), (27, 1000))
        temp.ingest(s.delivery("different reading", replace(fresh, value=30)))
        self.assertEqual(temp.project(s.a)["temperature"].reason, "ambiguous")

        active = Bound(s.a.key, "on_air_utc", (s.start + 100, s.stop - 100), "observed")
        meter = Sample(("station", "meter"), s.start + 500, s.stop - 500, 0.20, uncertainty=10)
        for bad in (replace(meter, sensor=("station", "other-port")), replace(meter, end=s.stop + 1),
                    replace(meter, start=s.start + 101, uncertainty=10)):
            r = s.replay(base + [s.delivery("on", active), s.delivery("meter", bad)]).project(s.a)
            self.assertEqual(r["forward_power"].reason, "no in-path on-air sample")
        ledger = s.replay(base + [s.delivery("meter", meter)])
        self.assertIsNone(ledger.project(s.a)["forward_power"].value)
        ledger.ingest(s.delivery("on", active))
        self.assertEqual(ledger.project(s.a)["forward_power"].value, 0.20)
        self.assertIsNone(ledger.project(s.a)["reflected_power"].value)
        ledger.ingest(s.delivery("reverse", replace(meter, sensor=("station", "return"), value=0.01)))
        self.assertEqual(ledger.project(s.a)["reflected_power"].value, 0.01)
        self.assertEqual(ledger.project(s.a)["forward_power"].value, 0.20)
        self.assertIsNone(ledger.project(s.b)["forward_power"].value)

    def test_partial_clock_coverage(self):
        s = self.s
        later = replace(s.mapping, first_mono=s.a.start_mono + 1, utc_minus_mono=s.offset + NS)
        short = replace(s.mapping, last_mono=s.a.start_mono + 1)
        for maps in ([s.delivery("clock-map", short, 2)], [s.delivery("later", later)]):
            view = s.replay([s.a] + s.base() + maps).project(s.a)
            self.assertEqual(view["launch_offset_ns"].value, (1000, 10))
            self.assertIsNone(view["path"].value)
        for stop in (None, s.a.start_mono - 1):
            frame = replace(s.a, end_mono=stop)
            view = s.replay([frame] + s.base()).project(frame)
            self.assertIsNone(view["filter"].value)

    def test_overlapping_observation_times(self):
        s = self.s
        a = replace(s.initial, at=s.start - 110, uncertainty=20)
        b = replace(a, at=s.start - 100, value="low")
        samples = [Sample(("station", "therm"), t.at, t.at, i, t.uncertainty) for i, t in enumerate((a, b))]
        rows = [s.delivery(str(i), x) for i, x in enumerate([a, b] + samples)]
        view = s.replay([s.a] + s.base() + rows).project(s.a)
        for field in ("path", "temperature"):
            self.assertEqual((view[field].value, view[field].reason), (None, "ambiguous"))

    def test_revision_fork_and_repair(self):
        s = self.s
        first = s.delivery("arm", Bound(s.a.key, "uncertainty_ns", 50, "arm"))
        second = replace(first, fact=replace(first.fact, key=s.b.key))
        repaired = replace(second, revision=2)
        for rows in ([first, second], [second, first]):
            ledger = s.replay([s.a, s.b] + rows)
            for f in (s.a, s.b):
                self.assertEqual(ledger.project(f)["arm_uncertainty_ns"].reason, "conflicting source revision")
            ledger.ingest(repaired)
            self.assertIsNone(ledger.project(s.a)["arm_uncertainty_ns"].value)
            self.assertEqual(ledger.project(s.b)["arm_uncertainty_ns"].value, 50)

    def test_malformed_measurements(self):
        s = self.s
        active = Bound(s.a.key, "on_air_utc", (s.start, s.stop), "observed")
        good = Sample(("station", "meter"), s.start + 100, s.stop - 100, 1)
        for bad in (replace(good, start=s.stop + NS), replace(good, uncertainty=-100),
                    replace(good, value=float("nan")), replace(good, value=float("inf"))):
            projection = s.replay([s.a] + s.base() + [s.delivery("on", active),
                                  s.delivery("meter", bad)]).project(s.a)
            self.assertIsNone(projection["forward_power"].value)

    def test_same_executor_id_in_other_family(self):
        s = self.s
        other = "pico" if self.producer == "pi" else "pi"
        frame = replace(s.a, key=(other, *s.a.key[1:]))
        rows = [frame, s.delivery("clock", replace(s.mapping, boot=frame.boot)),
                s.delivery("selector", replace(s.initial, boot=frame.boot)),
                s.delivery("therm", Sample(("station", "therm"), s.start-100, s.start-100, 18))]
        view = s.replay(rows + s.base()).project(frame)
        self.assertIsNone(view["path"].value)
        self.assertIsNone(view["temperature"].value)

    def test_contradictory_completion_replay(self):
        s = self.s
        conflict = replace(s.a, end_mono=s.stop)
        for order in ([conflict, s.a], [s.a, conflict]):
            ledger = s.replay(s.base() + order + [s.b, s.a])
            self.assertEqual(ledger.project(s.a)["path"].reason, "conflicting completion")
            self.assertEqual(ledger.project(s.b)["path"].value, "vertical")

    def test_missing_capture_start(self):
        captures = current_captures()
        if self.producer == "pi":
            t = next(r["terminal"] for r in captures["scheduled"]["records"] if r.get("terminal"))
            t["start_observed"] = None
        else:
            c = next(r["completion"] for r in captures["pico"]["records"] if r.get("completion"))
            c["start_monotonic_ns"] = None
        frames = captured_pairs(captures)[self.producer]
        self.assertEqual(len(frames), 2)
        s = self.s
        result = s.replay(frames + s.base()).project(frames[0])
        self.assertIsNone(result["launch_offset_ns"].value)
        self.assertIsNone(result["filter"].value)

    def test_late_registration_move_and_power_evidence(self):
        s = self.s
        sample = Sample(("station", "meter"), s.start + 500, s.stop - 500, 0)
        active = Bound(s.a.key, "on_air_utc", (s.start, s.stop), "observed")
        rows = [s.a] + s.base() + [s.delivery("on", active), s.delivery("sample", sample)]
        reg = next(i for i in s.instruments if i.sensor == sample.sensor)
        replay = Replay(NS)
        for item in rows:
            replay.ingest(item)
        self.assertIsNone(replay.project(s.a)["forward_power"].value)
        replay.ingest(s.delivery("registration", reg))
        power = replay.project(s.a)["forward_power"]
        self.assertEqual(power.value, 0)
        self.assertEqual({k[1] for k, rev in power.evidence},
                         {"clock-map", "wiring", "initial", "on", "sample", "registration"})
        move = s.delivery("move", replace(reg, first=sample.end, point="loop"))
        end = s.delivery("registration", replace(reg, until=sample.end), 2)
        for extra in ([end, move], [move, end]):
            ledger = Replay(NS)
            for item in extra + rows + [s.delivery("registration", reg)]:
                ledger.ingest(item)
            self.assertIsNone(ledger.project(s.a)["forward_power"].value)
        replay.ingest(s.delivery("on", replace(active, value=(s.start,)), 2))
        self.assertIsNone(replay.project(s.a)["forward_power"].value)

    def test_half_open_switch_boundaries(self):
        s = self.s
        for at, value in ((s.start - 10, "loop"), (s.start - 9, None), (s.stop + 9, None),
                          (s.stop + 10, "vertical")):
            row = s.delivery("edge", replace(s.switch, at=at))
            ledger = s.replay([s.a] + s.base() + [row])
            self.assertEqual(ledger.project(s.a)["path"].value, value)

    def test_direct_path_with_partial_contradiction(self):
        s = self.s
        direct = s.delivery("direct", Bound(s.a.key, "path", "loop", "whole_frame"))
        for until, expected in ((s.start + 20, None), (s.start - 11, "loop")):
            expires = s.delivery("initial", replace(s.initial, until=until), 2)
            view = s.replay([s.a, direct, expires] + s.base()).project(s.a)
            self.assertEqual(view["path"].value, expected)

    def test_sensor_identity_quantity_and_revision_scope(self):
        s = self.s
        original = Sample(("station", "meter"), s.start + 100, s.stop - 100, 0.3)
        on = s.delivery("on", Bound(s.a.key, "on_air_utc", (s.start, s.stop), "observed"))
        base = [s.a, on] + s.base()
        for bad in (replace(original, sensor=("remote", "meter")), replace(original, value=-0.1),
                    replace(original, value=True)):
            result = s.replay(base + [s.delivery("sample", bad)]).project(s.a)
            self.assertIsNone(result["forward_power"].value)
        valid = s.delivery("sample", original)
        fork = replace(valid, fact=replace(original, sensor=("remote", "meter")))
        for order in ([valid, fork], [fork, valid]):
            ledger = s.replay(base + order)
            self.assertEqual(ledger.project(s.a)["forward_power"].reason, "conflicting source revision")
            ledger.ingest(replace(valid, revision=2))
            self.assertEqual(ledger.project(s.a)["forward_power"].value, 0.3)

    def test_conflicting_payload_on_duplicate_capture(self):
        captures = current_captures()
        family = self.producer
        page = captures["scheduled" if family == "pi" else "pico"]
        key = "terminal" if family == "pi" else "completion"
        original = next(record for record in page["records"] if record.get(key))
        duplicate = json.loads(json.dumps(original))
        if family == "pi":
            payload = duplicate[key]["context"]["wspr"]["value"]["payload50"]
            payload["value"] = "0000000000001"
        else:
            duplicate[key]["frame"]["payload50"] = "0000000000001"
        page["records"].append(duplicate)
        frames = captured_pairs(captures)[family]
        self.assertEqual(len(frames), 3)
        for order in (frames, frames[::-1]):
            view = self.s.replay(order + self.s.base())
            self.assertEqual(view.project(self.s.a)["path"].reason, "conflicting completion")
            self.assertEqual(view.project(self.s.b)["path"].value, "vertical")


class PiMetadata(MetadataCases, unittest.TestCase):
    producer = "pi"

    def test_native_selector_from_scheduler_gpio_write(self):
        captures = current_captures()
        frames = captured_pairs(dict(captures, scheduled=captures["native_selector"]))["pi"]
        self.assertEqual([frame.selector_position() for frame in frames], [("GPIO17", "low")] * 2)
        station = Station(frames)
        wiring = replace(station.route, first=frames[0].admitted_mono, until=frames[1].end_mono,
                         clock=frames[0].boot)
        ledger = station.replay([*frames, station.delivery("wiring", wiring)])
        self.assertEqual([ledger.project(frame)["selected_path"].value for frame in frames], ["loop", "loop"])

    def test_journal_selector_command_requires_session_and_bounded_delay(self):
        a, b = self.s.a, self.s.b
        pair = (a, b)
        # Illustrative journal fields and independent session/delay evidence around captured frame times.
        session = NativeJournalSession(a.boot, "1"*32, "2"*32, "3"*32, 1000)
        message = "[BandGPIO] Unified scheduler selector asserted band 20m, GPIO 17, polarity active low, result ok"
        row = {"MESSAGE": message, "PRIORITY": "7", "WSPRRY_INGRESS": "native", "WSPRRY_ORIGIN_KIND": "pi",
               "WSPRRY_LOG_SCHEMA": "wsprry-log/1", "WSPRRY_EVENT": "PI_LOG", "_SYSTEMD_UNIT": "wsprrypi.service",
               "_BOOT_ID": session.os_boot, "_SYSTEMD_INVOCATION_ID": session.invocation,
               "WSPRRY_ORIGIN_ID": a.key[1], "WSPRRY_ORIGIN_BOOT": session.logger_boot,
               "WSPRRY_ORIGIN_MONOTONIC_NS": str(b.start_mono + 2000)}
        self.assertEqual(selector_command(pair, row, session), (b.key, 17, False))
        self.assertEqual(selector_command(pair, dict(row, MESSAGE=message.replace("asserted", "deasserted")), session),
                         (b.key, 17, True))
        for field, value in (("_BOOT_ID", "other"), ("_SYSTEMD_INVOCATION_ID", "other"),
                             ("WSPRRY_ORIGIN_BOOT", b.key[2]), ("WSPRRY_ORIGIN_ID", "other"),
                             ("WSPRRY_INGRESS", "udp"), ("WSPRRY_ORIGIN_MONOTONIC_NS", str(b.end_mono)),
                             ("MESSAGE", message.replace("20m", "80m")), ("MESSAGE", message.replace("ok", "failed")),
                             ("MESSAGE", message.replace("asserted", "prepared")),
                             ("MESSAGE", message.replace("asserted", "assert").replace("result ok", "drive disabled"))):
            with self.subTest(field=field, value=value):
                self.assertIsNone(selector_command(pair, dict(row, **{field: value}), session))
        self.assertIsNone(selector_command(pair, row, None))
        self.assertIsNone(selector_command(pair, row, replace(session, max_log_delay_ns=b.end_mono-a.admitted_mono)))
        self.assertIsNone(selector_command((b, replace(b, key=a.key)), row, session))
        partial = replace(a, end_mono=int(row["WSPRRY_ORIGIN_MONOTONIC_NS"])-500)
        self.assertIsNone(selector_command((partial, b), row, session))
        self.assertIsNone(self.s.replay(pair).project(b)["path"].value)

    def test_native_gpio_parent_is_bound_per_frame(self):
        # Illustrative physical-backend context in copies of the two simulated terminal records.
        captures = current_captures()
        self.assertIsNone(gpio_clock_parent(self.s.a))
        terminals = [r["terminal"] for r in captures["scheduled"]["records"] if "terminal" in r]
        for terminal, parent, rate in zip(terminals, ("plld", "oscillator"), ("500000000", "19200000"), strict=True):
            gpio = dict(intrinsic_ppm=0, additional_ppm=0, effective_ppm=0, selected_component_ppm=0,
                        residual_ppm=0, mode="fixed_manual", parent={"state": "known", "value": parent},
                        nominal_parent_hz={"state": "known", "value": rate},
                        reference_observed_utc_s={"state": "unavailable", "reason": "not_captured"})
            terminal["context"].update(backend="rpi_gpio", trust="local_execution_owner",
                                       correction={"state": "known", "value": {
                                           "input_ppm": 0, "committed_gpio": {"state": "known", "value": gpio}}})
        a, b = captured_pairs(captures)["pi"]
        self.assertEqual([gpio_clock_parent(f) for f in (a, b)], ["plld", "oscillator"])
        self.assertTrue(all(self.s.replay((a, b)).project(f)["rf"].value is None for f in (a, b)))
        terminals[1]["context"]["correction"]["value"]["committed_gpio"]["value"]["parent"] = {
            "state": "unavailable", "reason": "not_captured"}
        self.assertIsNone(gpio_clock_parent(captured_pairs(captures)["pi"][1]))

    def test_partial_native_context_preserves_receipt(self):
        captures = current_captures()
        t = next(r["terminal"] for r in captures["scheduled"]["records"] if r.get("terminal"))
        for field in ("planned_start_utc_ns", "frequency"):
            t["context"][field] = {"state": "unavailable", "reason": "not_captured"}
        frames = captured_pairs(captures)["pi"]
        self.assertEqual(len(frames), 2)
        frame = frames[0]
        s = self.s
        ledger = s.replay(frames + s.base() + [s.delivery("arm", Bound(frame.key, "uncertainty_ns", 0, "arm"))])
        view = ledger.project(frame)
        self.assertEqual(view["arm_uncertainty_ns"].value, 0)
        self.assertIsNone(view["launch_offset_ns"].value)
        self.assertIsNone(view["filter"].value)


class PicoMetadata(MetadataCases, unittest.TestCase):
    producer = "pico"

    def test_pico_live_selector_and_reference_fields(self):
        a, b = self.s.a, self.s.b
        target = {"scope": "member", "device_id": a.key[1], "boot_id": a.key[2]}
        # Field excerpts of control responses. The saved replacement takes effect on restart.
        status = {"schema": "filter-selector", "target": target, "selected_id": 1, "selection_known": True,
                  "rf_active": True, "output_active": True}
        self.assertEqual(pico_context(b, status), {})
        sample_end = a.start_mono - NS
        sample = {"start_raw_ns": str(sample_end-10*NS), "observed_raw_ns": str(sample_end),
                  "duration_ns": str(10*NS), "endpoint_uncertainty_ns": "1000", "plan_generation": "7",
                  "observed_millihz": "1000000000"}
        si = {"schema": "si5351", "target": target, "saved": {"reference_source": "crystal"},
              "boot_active": {"reference_source": "external_xa"}, "pending_restart": True,
              "runtime": {"reference_measurement": sample, "reference_output": "register_disabled",
                          "clock_reference_observed_raw_ns": str(sample_end), "enable_command_completed_ns": "0"}}
        expected = {"configured_input": "external_xa", "preceding_loopback": (sample_end-10*NS, sample_end, "7", "1000000000")}
        self.assertEqual(pico_context(a, si, max_sample_age_ns=2*NS), expected)
        for frame, age in ((b, 2*NS), (a, NS), (replace(a, start_mono=sample_end), 2*NS)):
            self.assertEqual(pico_context(frame, si, max_sample_age_ns=age), {"configured_input": "external_xa"})
        self.assertEqual(pico_context(a, dict(si, target=dict(target, boot_id="other"))), {})
        self.assertEqual(pico_context(a, dict(si, boot_active=None, runtime=None)), {})
        for frame in (a, b):
            c = json.loads(frame.completion_body)
            self.assertTrue({"selected_id", "reference_source", "prepared_input"}.isdisjoint(c.keys() | c["frame"].keys()))
            self.assertIsNone(self.s.replay((a, b)).project(frame)["rf"].value)
            self.assertIsNone(self.s.replay((a, b)).project(frame)["path"].value)

    def test_pico_prepared_calibration_uses_exact_job(self):
        a, b = self.s.a, self.s.b
        target = {"scope": "member", "device_id": b.key[1], "boot_id": b.key[2]}
        selected = b.start_mono - NS
        doc = {"schema": "rf-calibration", "target": target,
               "selection": {"next_ppb": 999, "prepared_ppb": -110, "prepared_source": "gps",
                             "prepared_input": {"job_id": json.loads(b.completion_body)["job"],
                                                "selected_raw_ns": str(selected)}}}
        self.assertEqual(prepared_gps_correction((a, b), doc), (b.key, -110, selected))
        self.assertIsNone(prepared_gps_correction((a,), doc))
        self.assertIsNone(prepared_gps_correction((b, replace(b, key=a.key)), doc))
        self.assertIsNone(prepared_gps_correction((a, b), dict(doc, target=dict(target, boot_id="other"))))
        self.assertIsNone(prepared_gps_correction((a, b), dict(doc, selection={"next_ppb": 999})))

    def test_retained_usb_count_uses_capture_tick(self):
        a, b = self.s.a, self.s.b
        tick = a.start_mono - NS
        msg = f"seq=40 coherent=1 edges=12000000 raw_ns={tick} error_ns=500 plan=7 capture=2"
        row = {"_SYSTEMD_UNIT": "wsprrypi.service", "SYSLOG_IDENTIFIER": "wsprrypico",
               "WSPRRY_LOG_SCHEMA": "wsprry-log/1", "WSPRRY_INGRESS": "usb", "WSPRRY_ORIGIN_KIND": "pico",
               "WSPRRY_COLLECTOR_ID": "collector", "WSPRRY_PROFILE_ID": "profile", "WSPRRY_EVENT": "GPS_COUNT",
               "WSPRRY_ORIGIN_ID": a.key[1], "WSPRRY_ORIGIN_BOOT": a.key[2], "MESSAGE": msg,
               "WSPRRY_ORIGIN_MONOTONIC_NS": str(b.end_mono)}
        self.assertEqual(preceding_usb_count(a, row, "collector", "profile", 2*NS), (tick, 12000000, 7, 2))
        self.assertIsNone(preceding_usb_count(b, row, "collector", "profile", 2*NS))
        for field, value in (("WSPRRY_INGRESS", "udp"), ("WSPRRY_ORIGIN_BOOT", "other"),
                             ("WSPRRY_PROFILE_ID", "other"), ("MESSAGE", msg.replace("coherent=1", "coherent=0")),
                             ("MESSAGE", msg.replace("capture=2", "capture=0"))):
            with self.subTest(field=field):
                self.assertIsNone(preceding_usb_count(a, dict(row, **{field: value}), "collector", "profile", 2*NS))
