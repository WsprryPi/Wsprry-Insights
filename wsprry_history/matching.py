"""Frame projection and spot matching for trusted, schema-validated History pages."""

import re
from collections import defaultdict
from dataclasses import dataclass

NS = 10**9
PERIOD = 120 * NS
GRID = re.compile(r"[A-R]{2}[0-9]{2}(?:[A-X]{2})?", re.ASCII)
CALL = re.compile(r"[A-Z0-9]+(?:/[A-Z0-9]+)*", re.ASCII)
PAYLOAD = re.compile(r"[0-3][0-9a-f]{12}")
POWERS = {0, 3, 7, 10, 13, 17, 20, 23, 27, 30, 33, 37, 40, 43, 47, 50, 53, 57, 60}


@dataclass(frozen=True)
class Frame:
    key: tuple
    time: int
    center: int
    kind: int
    calls: frozenset
    grid: str | None
    hash: int | None
    power: int
    bits: str
    hash_input: str | None


@dataclass(frozen=True)
class Spot:
    slot: int  # Start of an identified UTC WSPR-2 slot, in ns.
    freq: int  # Normalized receiver frequency, in Hz.
    code: int | None  # Modern wspr.live mode code. Examples use its post-2023 mapping.
    band: int
    call: str
    grid: str | None
    power: int | None
    raw_hash: int | None = None  # Only when the source explicitly supplies the on-air hash.


def known(container, name):
    field = container.get(name, {})
    return field.get("value") if field.get("state") == "known" else None


def pi_completions(pages, *, software_fixture=False):
    result = []
    conflicts = set()
    for page in pages:
        if page.get("contract") != "wsprrypi.history-observation" or page.get("major") != 1:
            continue
        for record in page["records"]:
            t = record.get("terminal")
            if not t:
                continue
            c = t["context"]
            owner = c["trust"] == "local_execution_owner" and c["backend"] in (
                "si5351",
                "rpi_gpio",
                "rp1_gpclk",
            )
            simulated = (
                software_fixture and c["trust"] == "software_fixture" and c["backend"] == "simulated"
            )
            if c["source"] != "native_pi" or not (owner or simulated) or c["mode"] != "wspr":
                continue
            index = c["key"]["frame"]
            key = ("pi", c["executor_id"], page["stream"]["producer_boot"], c["key"]["run"], index)
            if (t["outcome"], t["source_outcome"], t["reason"], t["cleanup"]) != (
                "complete",
                "complete",
                "confirmed",
                "confirmed",
            ):
                conflicts.add(key)
                continue
            result.append((key, t))
    return [(key, t) for key, t in result if key not in conflicts]


def pi_frames(pages, *, software_fixture=False):
    result = []
    for key, t in pi_completions(pages, software_fixture=software_fixture):
        c = t["context"]
        index = key[-1]
        w = known(c, "wspr")
        time, frequency = known(c, "planned_start_utc_ns"), known(c, "frequency")
        if not w or not time or not frequency:
            continue
        kind = {
            "type1_single": 1,
            "type2_single": 2,
            "type3_single": 3,
            "type2_type3_paired": {1: 2, 2: 3}.get(index),
        }.get(w["plan"])
        call, grid = known(w, "frame_callsign"), known(w, "frame_locator")
        if kind == 3 and call and call.startswith("<") and call.endswith(">"):
            inner = call[1:-1]
        else:
            inner = None
        calls = frozenset(x for x in (call, known(w, "alternate_call")) if x and kind != 3)
        result.append(
            Frame(
                key,
                int(time),
                int(frequency["nhz"]),
                kind,
                calls,
                grid,
                known(w, "call_hash"),
                known(w, "advertised_dbm"),
                known(w, "payload50"),
                inner,
            )
        )
    return result


def pico_completions(pages):
    result = []
    bindings = defaultdict(set)
    conflicts = set()
    for page in pages:
        if page.get("state") != "ready":
            continue
        for r in page["records"]:
            receipt = tuple(r[k] for k in ("pi", "pico", "assignment", "epoch", "boot", "sequence"))
            if r["kind"] == "completion_conflict":
                conflicts.add(receipt)
                continue
            c = r.get("completion")
            if (
                r["kind"] != "completion"
                or not c
                or c["mode"] != "wspr"
                or c["cleanup"] != "device_confirmed_inactive"
            ):
                continue
            w = c.get("frame")
            if not w:
                continue
            key = ("pico", r["pico"], r["boot"], c["occurrence"])
            bindings[receipt].add(key)
            result.append((key, c))
    invalid = {
        key for receipt, keys in bindings.items() if receipt in conflicts or len(keys) != 1 for key in keys
    }
    return [(key, c) for key, c in result if key not in invalid]


def pico_frames(pages):
    result = []
    for key, c in pico_completions(pages):
        w = c["frame"]
        calls = frozenset(x for x in (w["encoded_call"], w["alternate_call"]) if x)
        result.append(
            Frame(
                key,
                int(c["planned_start_utc_ns"]),
                int(w["nominal_center_nhz"]),
                w["type"],
                calls,
                w["encoded_grid"],
                w["call_hash"],
                w["advertised_dbm"],
                w["payload50"],
                w["hash_input"],
            )
        )
    return result


# WSPR Live band identifiers and corresponding amateur-band frequency ranges (Hz).
BANDS = {
    -1: (135700, 137800),
    0: (472000, 479000),
    1: (1800000, 2000000),
    3: (3500000, 4000000),
    5: (5250000, 5450000),
    7: (7000000, 7300000),
    10: (10100000, 10150000),
    14: (14000000, 14350000),
    18: (18068000, 18168000),
    21: (21000000, 21450000),
    24: (24890000, 24990000),
    28: (28000000, 29700000),
    50: (50000000, 54000000),
    70: (70000000, 71000000),
    144: (144000000, 148000000),
    432: (420000000, 450000000),
    1296: (1240000000, 1300000000),
}


def band(center):
    return next((code for code, (low, high) in BANDS.items() if low * NS <= center <= high * NS), None)


def wspr_hash(call):
    """Jenkins hashlittle, seed 146, for legal WSPR calls (at most 12 ASCII bytes)."""
    data = call.encode("ascii")
    if not 1 <= len(data) <= 12:
        return None
    mask = 0xFFFFFFFF
    seed = 0xDEADBEEF + len(data) + 146
    a, b, c = [(seed + int.from_bytes(data[i : i + 4], "little")) & mask for i in (0, 4, 8)]

    def mix(x, y, r):
        return ((x ^ y) - ((y << r) | (y >> (32 - r)))) & mask

    c = mix(c, b, 14)
    a = mix(a, c, 11)
    b = mix(b, a, 25)
    c = mix(c, b, 16)
    a = mix(a, c, 4)
    b = mix(b, a, 14)
    return mix(c, b, 24) & 32767


def receiver_call(text):
    if not isinstance(text, str) or not text.isascii():
        return None
    name = text.upper()
    if name in ("", "<...>"):
        return ""
    if name.startswith("<") and name.endswith(">"):
        name = name[1:-1]
    return name if CALL.fullmatch(name) else None


# WSPR information-word packing, as used by the Pi and Pico reference encoders.
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ "


def _packed_six(s):
    a, b, c, d, e, f = map(_ALPHABET.index, s)
    value = (a * 36 + b) * 10 + c
    for suffix in (d, e, f):
        value = value * 27 + suffix - 10
    return value


def _base_call(call):
    if not re.fullmatch(r"[0-9A-Z]{1,2}[0-9][A-Z]{1,3}", call):
        return None
    padded = call if call[2].isdigit() else " " + call
    if len(padded) > 6:
        return None
    return _packed_six(padded.ljust(6))


def _compound_word(call, power):
    left, slash, right = call.partition("/")
    if not slash:
        return None
    base = _base_call(left)
    if base is not None and re.fullmatch(r"[0-9A-Z]|[0-9]{2}", right):
        ext = 60000 + _ALPHABET.index(right) if len(right) == 1 else 60026 + int(right)
    else:
        base = _base_call(right)
        if base is None or not re.fullmatch(r"[0-9A-Z]{1,3}", left):
            return None
        ext = 0
        for char in left.rjust(3):
            ext = ext * 37 + _ALPHABET.index(char)
    return (base << 22) + ((ext & 32767) << 7) + power + 65 + (ext >= 32768)


def agrees_with_station(frame, body):
    """Cross-check the encoded identity against station details retained by its owner."""
    if frame.key[0] == "pi":
        w = known(body["context"], "wspr")
        call, locator = known(w, "callsign"), known(w, "locator")
        primary = known(w, "frame_callsign")
        if not 1 <= frame.key[-1] <= w["frame_count"]:
            return False
    else:
        w = body["frame"]
        call, locator = w["station_call"], w["station_grid"]
        primary = w["encoded_call"]
    if frame.kind == 3:
        if call is not None and call not in (frame.hash_input, f"<{frame.hash_input}>"):
            return False
    elif primary is None or (call is not None and primary != call):
        return False
    return locator is None or frame.kind == 2 or frame.grid == locator[: 4 if frame.kind == 1 else 6]


def identifiable(frame, call_hash):
    """Require the projected fields to describe the actual 50 bits before attributing a reception."""
    if (
        not frame.bits
        or not PAYLOAD.fullmatch(frame.bits)
        or frame.power not in POWERS
        or frame.time % PERIOD != NS
    ):
        return False
    bits = int(frame.bits, 16)
    if frame.kind == 2:
        return (
            frame.grid is None
            and bool(frame.calls)
            and all(_compound_word(call, frame.power) == bits for call in frame.calls)
        )
    grid = frame.grid
    if not grid or not GRID.fullmatch(grid):
        return False
    if frame.kind == 3 and len(grid) == 6:
        name = frame.hash_input
        if (
            not name
            or not CALL.fullmatch(name)
            or len(name) > 12
            or frame.hash is None
            or call_hash(name) != frame.hash
        ):
            return False
        return bits == (_packed_six(grid[1:] + grid[:1]) << 22) + (frame.hash << 7) + 63 - frame.power
    if frame.kind != 1 or len(grid) != 4 or len(frame.calls) != 1:
        return False
    base = _base_call(next(iter(frame.calls)))
    locator = (
        (179 - 10 * (ord(grid[0]) - 65) - int(grid[2])) * 180
        + 10 * (ord(grid[1]) - 65)
        + int(grid[3])
    )
    return base is not None and bits == (base << 22) + (locator << 7) + frame.power + 64


def exclusion(frame, spot, width, call_hash, frequency_nhz=None):
    if any(type(x) is not int for x in (spot.code, spot.slot, spot.freq, spot.band)):
        return "unqualified report fields or mode"
    if spot.power is not None and type(spot.power) is not int:
        return "invalid power"
    if spot.grid is not None and not isinstance(spot.grid, str):
        return "invalid locator"
    if spot.code != 1 or spot.slot % PERIOD or frame.time != spot.slot + NS:
        return "incompatible cycle or mode"
    frequency = spot.freq * NS if frequency_nhz is None else frequency_nhz
    if (
        band(frame.center) is None
        or band(frame.center) != spot.band
        or band(frequency) != spot.band
    ):
        return "incompatible band"
    if (
        width is not None and abs(frame.center - frequency) > width
    ) or frame.power not in POWERS:
        return "outside receiver window or unsupported power"
    if spot.power is not None and spot.power != frame.power:
        return "advertised power differs"
    if not identifiable(frame, call_hash):
        return "incomplete or inconsistent frame identity"
    if spot.grid is not None and not (
        spot.grid.isascii() and GRID.fullmatch(spot.grid.upper())
    ):
        return "invalid reported locator"
    if frame.kind in (1, 3):
        precision = 4 if frame.kind == 1 else 6
        if (
            not frame.grid
            or len(frame.grid) != precision
            or not GRID.fullmatch(frame.grid)
        ):
            return "invalid encoded locator"
        if spot.grid:
            n = min(len(spot.grid), precision)
            if frame.grid[:n] != spot.grid[:n].upper():
                return "encoded locator differs"
    name = receiver_call(spot.call)
    if name is None:
        return "invalid receiver callsign"
    if frame.kind == 3:
        if not name and spot.raw_hash is None:
            return "missing hash evidence"
        if spot.raw_hash is not None and (
            type(spot.raw_hash) is not int or spot.raw_hash != frame.hash
        ):
            return "conflicting hash evidence"
        return (
            None
            if not name or call_hash(name) == frame.hash
            else "reported hash differs"
        )
    if (
        frame.kind in (1, 2)
        and spot.raw_hash is None
        and spot.call.upper() in frame.calls
    ):
        return None
    return "encoded callsign differs"


def candidate(frame, spot, width, call_hash):
    return exclusion(frame, spot, width, call_hash) is None


def assess(
    frames, spot, width, call_hash, *, frequency_nhz=None, gaps=(), disputed=False
):
    """Keep identity support independent of the final receiver frequency screen."""
    frequency = spot.freq * NS if frequency_nhz is None else frequency_nhz
    groups = defaultdict(set)
    for frame in frames:
        groups[frame.key].add(frame)
    support = []
    excluded = defaultdict(int)
    for key, copies in sorted(groups.items()):
        if len(copies) == 1:
            frame = next(iter(copies))
            reason = exclusion(frame, spot, None, call_hash, frequency)
            if reason:
                excluded[reason] += 1
            else:
                delta = frequency - frame.center
                support.append(
                    {
                        "key": key,
                        "residual_nhz": str(delta),
                        "within": abs(delta) <= width,
                    }
                )
        else:
            excluded["contradictory observer copies"] += 1
    passed = sum(c["within"] for c in support)
    blockers = []
    if len(support) == 1:
        key = support[0]["key"]
        blockers = [g for g in gaps if g["executor"] != ".".join(key[:2])]
    independent = None
    status, reason = "unmatched", "no compatible frame identity, cycle, band, and power"
    keys = []
    if disputed:
        reason = "contradictory source revisions"
    elif spot.code != 1:
        reason = "unqualified report mode"
    elif len(support) > 1:
        status, reason = "ambiguous", "multiple compatible physical frames"
        keys = [c["key"] for c in support]
    elif support:
        frame = next(iter(groups[support[0]["key"]]))
        if frame.kind == 3 and receiver_call(spot.call) not in ("", frame.hash_input):
            reason = "receiver expansion disagrees with accepted hash input"
        elif blockers:
            status, reason, keys = (
                "ambiguous",
                "competing executor coverage gap",
                [frame.key],
            )
        else:
            independent = frame.key
            if passed:
                status, reason, keys = (
                    "matched",
                    "unique identity within receiver window",
                    [frame.key],
                )
            else:
                reason = "independent identity outside receiver window"
    return {
        "status": status,
        "reason": reason,
        "candidates": keys,
        "support": support,
        "pre_filter": len(support),
        "post_filter": passed,
        "independent_key": independent,
        "frequency_dependent": independent is not None and passed == 0,
        "screen_changed_support": passed != len(support),
        "frequency_only_choice_refused": len(support) > 1 and passed == 1,
        "exclusions": dict(excluded),
        "coverage_blockers": blockers,
    }


def decide(frames, spot, width, call_hash):
    result = assess(frames, spot, width, call_hash)
    return result["status"], set(result["candidates"])
