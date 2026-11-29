"""Build a conservative UTC enclosure from the Pi USB importer's retained GPS_PPS journal fields."""
import re
from dataclasses import dataclass

from metadata_rules import Bound
from wsprry_history.matching import NS


@dataclass(frozen=True)
class PpsQualification:
    revision: str
    collector: str
    profile: str
    boot: tuple  # Physical Pico and clock epoch covered by the calibrated receiver setup.
    first_raw: int
    until_raw: int
    error_ns: int  # Independent bound on pulse edge placement in both time coordinates.


MESSAGE = re.compile(r"seq=(\d{1,20}) raw_ns=(\d{1,20}) utc_ns=(\d{1,20}) admitted=([01]) nominal_nhz=(\d{1,20})", re.ASCII)


def usb_pps_window(frame, records, qualification):
    """The fixture requires a continuous, ordered run of qualified one-second pulses."""
    q = qualification
    start, stop = frame.start_mono, frame.end_mono
    if (q is None or frame.boot != q.boot or frame.boot[0] != "pico" or type(q.error_ns) is not int
            or q.error_ns < 0 or start is None or stop is None or not start < stop):
        return None

    expected = {"_SYSTEMD_UNIT": "wsprrypi.service", "SYSLOG_IDENTIFIER": "wsprrypico",
                "WSPRRY_LOG_SCHEMA": "wsprry-log/1", "WSPRRY_INGRESS": "usb", "WSPRRY_ORIGIN_KIND": "pico",
                "WSPRRY_COLLECTOR_ID": q.collector, "WSPRRY_PROFILE_ID": q.profile,
                "WSPRRY_ORIGIN_ID": q.boot[1], "WSPRRY_ORIGIN_BOOT": q.boot[2], "WSPRRY_EVENT": "GPS_PPS"}
    pulses = {}
    journal_ids = {}
    for row in records:
        if any(row.get(field) != value for field, value in expected.items()):
            continue
        body = MESSAGE.fullmatch(row.get("MESSAGE", ""))
        if not body:
            return None
        seq, raw, utc, admitted, _ = map(int, body.groups())
        if raw - q.error_ns < q.first_raw or raw + q.error_ns >= q.until_raw:
            continue
        if min(seq, raw, utc) == 0 or max(seq, raw, utc) >= 2**64:
            return None
        origin = row.get("WSPRRY_ORIGIN_SEQUENCE", "")
        dropped = row.get("WSPRRY_DROPPED", "")
        if not origin.isascii() or not origin.isdecimal() or not dropped.isascii() or not dropped.isdecimal():
            return None
        entry = (raw, utc, admitted, int(origin), int(dropped))
        if pulses.setdefault(seq, entry) != entry or journal_ids.setdefault(int(origin), seq) != seq:
            return None

    ordered = sorted(pulses)
    if any(pulses[i][0] >= pulses[j][0] for i, j in zip(ordered, ordered[1:])):
        return None
    before = [seq for seq, (raw, _, ok, _, _) in pulses.items() if ok and raw + q.error_ns <= start]
    after = [seq for seq, (raw, _, ok, _, _) in pulses.items() if ok and stop <= raw - q.error_ns]
    if not before or not after:
        return None
    left, right = max(before), min(after)
    run = sorted((seq, pulse) for seq, pulse in pulses.items() if left <= seq <= right)
    if len(run) < 2 or len(run) != right - left + 1:
        return None
    for (_, prev), (_, cur) in zip(run, run[1:]):
        if (not cur[2] or cur[0] <= prev[0] or cur[1] - prev[1] != NS
                or cur[3] <= prev[3] or cur[4] != prev[4]):
            return None
    # The edge-to-second binding and error come from the qualification; the producer's
    # admitted flag, GPS_COUNT error, and outer journal timestamps cannot supply them.
    interval = (run[0][1][1] - q.error_ns, run[-1][1][1] + q.error_ns)
    provenance = (q, tuple(pulse[3] for _, pulse in run))
    return Bound(frame.key, "execution_window_utc", interval, "observed", provenance)
