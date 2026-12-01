"""Collector join contract fixture. Inputs represent authorized, normalized observations in ns."""
import json
from collections import defaultdict
from dataclasses import dataclass, replace
from math import isfinite


@dataclass(frozen=True)
class Execution:
    key: tuple
    band: int | None
    planned: int | None
    start_mono: int | None
    end_mono: int | None
    completion_body: str  # Canonical producer body, excluding the observer receipt envelope.
    admitted_mono: int | None = None

    @property
    def boot(self):
        return self.key[:3]  # source family, physical executor, boot

    def selector_position(self):
        """Read the hardware selector from a validated completion, including older stored rows."""
        body = json.loads(self.completion_body)
        selected = (body if self.key[0] == "pi" else body["frame"]).get("selector", {})
        if selected.get("state") != "selected":
            return None
        if self.key[0] == "pi":
            return f"GPIO{selected['gpio']}", "high" if selected["high"] else "low"
        if "i2c_pattern" in selected:
            return "i2c_pattern", str(selected["i2c_pattern"])
        return "filter_id", str(selected["filter_id"])


@dataclass(frozen=True)
class Mapping:
    boot: tuple
    first_mono: int
    last_mono: int  # Exclusive validity bound for observations.
    utc_minus_mono: int
    uncertainty: int


@dataclass(frozen=True)
class Route:
    executor: tuple
    band: int
    first: int
    until: int | None
    filter_id: str | None
    fixed_path: str | None
    selector: str | None
    levels: tuple = ()  # (pin level, antenna path) pairs in this dated wiring revision.
    clock: tuple | None = None  # None denotes UTC; otherwise (family, device, boot) monotonic ns.


@dataclass(frozen=True)
class Transition:
    boot: tuple
    channel: str
    at: int
    until: int  # Known coverage ends here or at the next transition.
    value: str
    provenance: str
    uncertainty: int = 0
    clock: tuple | None = None  # None denotes UTC; otherwise (family, device, boot) monotonic ns.


@dataclass(frozen=True)
class Bound:
    key: tuple
    quantity: str
    value: object
    phase: str
    provenance: tuple = ()


@dataclass(frozen=True)
class Instrument:
    sensor: tuple  # Registration authority and local sensor ID.
    executor: tuple
    point: str  # Oscillator ID or RF output path.
    quantity: str
    unit: str
    first: int
    until: int | None
    clock: tuple | None = None  # None denotes UTC; otherwise (family, device, boot) monotonic ns.


@dataclass(frozen=True)
class Sample:
    sensor: tuple  # Registration authority and local sensor ID.
    start: int
    end: int
    value: float
    uncertainty: int = 0
    clock: tuple | None = None  # None denotes UTC; otherwise (family, device, boot) monotonic ns.


@dataclass(frozen=True)
class Delivery:
    source_id: tuple  # Reporting source and its stable observation ID.
    revision: int
    received: int
    fact: object


@dataclass(frozen=True)
class Reading:
    value: object = None
    reason: str = ""
    evidence: tuple = ()
    age_ns: int | None = None


def supported(reading, *dependencies):
    evidence = set(reading.evidence)
    for dependency in dependencies:
        evidence.update(dependency.evidence)
    return replace(reading, evidence=tuple(sorted(evidence)))


def latest(rows, lower, upper):
    """Every candidate that could tie or follow all others in effective time."""
    if not rows:
        return []
    cutoff = max(lower(item) for _, item in rows)
    return [(key, item) for key, item in rows if upper(item) >= cutoff]


class Replay:
    """Rebuild projections from retained observations, independent of delivery order."""
    fields = ("correction_ppb", "arm_uncertainty_ns", "launch_offset_ns", "filter", "path", "selected_path",
              "utc", "rf", "temperature", "forward_power", "reflected_power")

    def __init__(self, freshness_ns):
        self.freshness = freshness_ns
        self.frames = {}
        self.history = defaultdict(dict)
        self.received = defaultdict(set)

    def ingest(self, item):
        if isinstance(item, Execution):
            self.frames.setdefault(item.key, set()).add(item)
        else:
            self.received[item.source_id, item.revision].add(item.received)
            revisions = self.history[item.source_id]
            revisions.setdefault(item.revision, set()).add(item.fact)

    def rows(self, kind):
        for identity, revisions in self.history.items():
            rev = max(revisions)
            for fact in revisions[rev]:
                if isinstance(fact, kind):
                    yield (identity, rev), fact

    def unique(self, rows, missing):
        rows = list(rows)
        evidence = tuple(sorted({key for key, _ in rows}))
        if any(len(self.history[identity][revision]) > 1 for identity, revision in evidence):
            return Reading(reason="conflicting source revision", evidence=evidence)
        if len(rows) != 1:
            return Reading(reason="ambiguous" if rows else missing, evidence=evidence)
        return Reading(rows[0][1], evidence=evidence)

    def state(self, boot, channel, first, end, clock=None):
        stream = [(key, t) for key, t in self.rows(Transition) if (t.boot, t.channel, t.clock) == (boot, channel, clock)]
        invalid = [key for key, t in stream if t.uncertainty < 0 or t.until <= t.at]
        if invalid:
            return Reading(reason="invalid transition", evidence=tuple(sorted(set(invalid))))
        crossing = [key for key, t in stream if t.at - t.uncertainty < end and t.at + t.uncertainty > first]
        if crossing:
            return Reading(reason="transition during or uncertain at frame", evidence=tuple(sorted(set(crossing))))
        prior = [(key, t) for key, t in stream if t.at + t.uncertainty <= first]
        possible = latest(prior, lambda t: t.at - t.uncertainty, lambda t: t.at + t.uncertainty)
        selected = self.unique(possible, "no state")
        if selected.value and selected.value.until < end:
            reason = "no state" if selected.value.until <= first else "coverage gap"
            return replace(selected, value=None, reason=reason)
        return selected

    def samples(self, executor, point, quantity, unit, clock=None):
        registrations = list(self.rows(Instrument))
        for key, sample in self.rows(Sample):
            if (sample.clock != clock or sample.start > sample.end or sample.uncertainty < 0 or
                    type(sample.value) not in (int, float) or not isfinite(sample.value) or
                    (quantity in ("forward", "reflected") and sample.value < 0)):
                continue
            first = sample.start - sample.uncertainty
            last = sample.end + sample.uncertainty
            overlap = [(k, i) for k, i in registrations if (i.sensor, i.clock) == (sample.sensor, clock)
                       and i.first <= last and (i.until is None or first < i.until)]
            if not any((i.executor, i.point, i.quantity, i.unit) == (executor, point, quantity, unit)
                       for _, i in overlap):
                continue
            registration = self.unique(overlap, "no instrument registration")
            i = registration.value
            if i and (i.first > first or (i.until is not None and i.until <= last)):
                registration = replace(registration, value=None, reason="partial instrument coverage")
            yield key, (sample, registration)

    def measurement(self, rows, missing):
        reading = self.unique(rows, missing)
        if reading.value is None:
            return reading
        sample, registration = reading.value
        if not registration.value:
            return supported(registration, reading)
        return supported(replace(reading, value=sample.value), registration)

    def temperature(self, executor, start, uncertainty, clock=None, earliest=None):
        cutoff = start - uncertainty if earliest is None else earliest
        eligible = [(key, pair) for key, pair in self.samples(executor, "oscillator", "temperature", "°C", clock)
                    if pair[0].end + pair[0].uncertainty <= cutoff]
        possible = latest(eligible, lambda p: p[0].end - p[0].uncertainty, lambda p: p[0].end + p[0].uncertainty)
        reading = self.measurement(possible, "no eligible temperature")
        if reading.value is None:
            return reading
        sample = possible[0][1][0]
        age = start - sample.end
        if age + uncertainty + sample.uncertainty > self.freshness:
            return replace(reading, value=None, reason="stale", age_ns=age)
        return replace(reading, age_ns=age)

    def paths(self, frame, first, end, direct, clock=None):
        routes = [(k, r) for k, r in self.rows(Route) if frame.band is not None and r.clock == clock
                  and (r.executor, r.band) == (frame.key[:2], frame.band)
                  and r.first < end and (r.until is None or first < r.until)]
        route = self.unique(routes, "no route")
        r = route.value
        if r and (r.first > first or (r.until is not None and r.until < end)):
            route = replace(route, value=None, reason="partial route coverage")
        inferred = filt = route
        if route.value:
            filt = replace(route, value=r.filter_id, reason="" if r.filter_id else "no filter recorded")
            if r.fixed_path:
                inferred = replace(route, value=r.fixed_path)
            else:
                position = self.state(frame.boot, r.selector, first, end, clock)
                inferred = supported(position, route)
                if position.value:
                    choices = [p for v, p in r.levels if v == position.value.value]
                    if len(choices) == 1:
                        inferred = replace(inferred, value=choices[0])
                    else:
                        reason = "ambiguous" if choices else "unmapped selector level"
                        inferred = replace(inferred, value=None, reason=reason)
        if direct.reason != "no bound evidence":
            if direct.value is None or (inferred.value and direct.value != inferred.value):
                inferred = supported(Reading(reason="contradictory path evidence"), direct, inferred)
            elif direct.value == inferred.value or inferred.reason in ("no route", "no state"):
                inferred = supported(direct, inferred)
        selected_path = replace(route, value=None, reason="no matching frame selector") if route.value else route
        position = frame.selector_position() if route.value and r.selector else None
        if route.value and position and position[0] == r.selector:
            choices = [path for level, path in r.levels if level == position[1]]
            if len(choices) == 1:
                selected_path = replace(route, value=choices[0], reason="")
            else:
                selected_path = replace(route, value=None, reason="ambiguous" if choices else "unmapped selector")
        return filt, inferred, selected_path

    def project(self, frame):
        candidates = self.frames[frame.key]
        if len(candidates) != 1:
            return dict.fromkeys(self.fields, Reading(reason="conflicting completion"))
        frame, = candidates

        result = self.project_utc(frame)
        start = frame.admitted_mono if frame.key[0] == "pi" else frame.start_mono
        end = frame.end_mono
        if start is None or end is None or start >= end:
            return result
        latest_launch = frame.start_mono if frame.start_mono is not None else end
        if not start <= latest_launch <= end:
            return result
        clock = frame.boot
        filt, path, selected_path = self.paths(frame, start, end, Reading(reason="no bound evidence"), clock)
        local = {"filter": filt, "path": path, "selected_path": selected_path, "rf": self.state(clock, "rf", start, end, clock),
                 "temperature": self.temperature(frame.key[:2], latest_launch, 0, clock, earliest=start)}
        mapping_keys = {key for key, m in self.rows(Mapping) if m.boot == clock}
        for field, reading in local.items():
            if not reading.evidence:
                continue
            previous = result[field]
            # Clock qualification alone cannot contradict an independently observed device-time fact.
            if previous.value is None and (not set(previous.evidence) - mapping_keys or previous.reason in (
                    "no state", "no route", "no eligible temperature", "no filter recorded")):
                result[field] = reading
            elif previous.value == reading.value or (field == "rf" and previous.value and reading.value
                                                     and previous.value.value == reading.value.value):
                result[field] = supported(reading, previous)
            else:
                result[field] = supported(Reading(reason="inconsistent clock-domain evidence"), previous, reading)
        if result["path"].value is None:
            for field in ("forward_power", "reflected_power"):
                if result[field].value is not None:
                    result[field] = result["path"]
        return result

    def project_utc(self, frame):
        def bound(quantity, phase):
            return self.unique(((k, f.value) for k, f in self.rows(Bound)
                                if (f.key, f.quantity, f.phase) == (frame.key, quantity, phase)), "no bound evidence")

        direct = bound("path", "whole_frame")
        start, stop = frame.start_mono, frame.end_mono
        maps = [(k, m) for k, m in self.rows(Mapping) if m.boot == frame.boot]
        launch = self.unique(((k, m) for k, m in maps if start is not None and m.first_mono <= start < m.last_mono),
                             "no valid start/clock mapping")
        if launch.value and launch.value.uncertainty < 0:
            launch = replace(launch, value=None, reason="invalid clock uncertainty")
        result = dict.fromkeys(self.fields, launch)
        result.update(correction_ppb=bound("correction_ppb", "applied"), arm_uncertainty_ns=bound("uncertainty_ns", "arm"))
        if direct.reason != "no bound evidence":
            result["path"] = direct
        if launch.value is None:
            # A known UTC enclosure for this execution can resolve wiring without a
            # device clock mapping. Its bounds are neither launch time nor RF airtime.
            if not maps:
                window = bound("execution_window_utc", "observed")
                interval = window.value
                if (isinstance(interval, tuple) and len(interval) == 2 and
                        all(type(t) is int for t in interval) and interval[0] < interval[1]):
                    filt, path, selected_path = self.paths(frame, *interval, direct)
                    result["filter"] = supported(filt, window)
                    result["path"] = supported(path, window)
                    result["selected_path"] = supported(selected_path, window)
            return result
        m = launch.value
        utc_start = start + m.utc_minus_mono
        if frame.planned is None:
            result["launch_offset_ns"] = replace(launch, value=None, reason="no planned UTC")
        else:
            result["launch_offset_ns"] = replace(launch, value=(utc_start - frame.planned, m.uncertainty))
        result["temperature"] = supported(self.temperature(frame.key[:2], utc_start, m.uncertainty), launch)
        whole = Reading(reason="no valid frame interval", evidence=launch.evidence)
        if stop is not None and start < stop:
            whole = self.unique(((k, x) for k, x in maps if x.first_mono <= stop and start < x.last_mono),
                                "no clock mapping")
            if whole.value and stop >= whole.value.last_mono:
                whole = replace(whole, value=None, reason="partial clock coverage")
        if whole.value is None:
            for field in ("selected_path", "filter", "utc", "rf", "forward_power", "reflected_power"):
                result[field] = whole
            if direct.reason == "no bound evidence":
                result["path"] = whole
            return result

        utc_stop = stop + m.utc_minus_mono
        first, end = utc_start - m.uncertainty, utc_stop + m.uncertainty
        for channel in ("utc", "rf"):
            result[channel] = supported(self.state(frame.boot, channel, first, end), whole)
        filt, path, selected_path = self.paths(frame, first, end, direct)
        result["filter"], result["path"] = supported(filt, whole), supported(path, whole)
        if frame.key[0] == "pi":
            admission = frame.admitted_mono
            if admission is None or admission > start:
                selected_path = Reading(reason="no valid selector interval")
            else:
                covering = [key for key, x in maps if x.first_mono <= stop and admission < x.last_mono]
                if len(covering) == 1 and m.first_mono <= admission:
                    _, _, selected_path = self.paths(frame, admission + m.utc_minus_mono - m.uncertainty, end, direct)
                else:
                    selected_path = Reading(reason="partial or ambiguous selector clock coverage")
        result["selected_path"] = supported(selected_path, whole)

        active = bound("on_air_utc", "observed")
        if active.value is not None:
            interval = active.value
            if not (isinstance(interval, tuple) and len(interval) == 2 and
                    all(type(t) is int for t in interval) and interval[0] < interval[1]):
                active = replace(active, value=None, reason="invalid active interval")
        for quantity in ("forward", "reflected"):
            reading = path if path.value is None else active
            if path.value and active.value:
                lo = max(utc_start + m.uncertainty, active.value[0])
                hi = min(utc_stop - m.uncertainty, active.value[1])
                rows = ((key, pair) for key, pair in self.samples(frame.key[:2], path.value, quantity, "W")
                        if lo <= pair[0].start - pair[0].uncertainty and pair[0].end + pair[0].uncertainty < hi)
                reading = self.measurement(rows, "no in-path on-air sample")
            result[quantity + "_power"] = supported(reading, active, result["path"], whole)
        return result
