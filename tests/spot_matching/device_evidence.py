"""Optional projections from source-shaped, authenticated records. No UTC conversion."""
import json
import re
from dataclasses import dataclass

from wsprry_history.matching import known


@dataclass(frozen=True)
class NativeJournalSession:
    frame_boot: tuple
    os_boot: str
    invocation: str
    logger_boot: str
    max_log_delay_ns: int  # Independent command-to-sink bound, including scheduling delay.


def selector_command(frames, row, session):
    """Return the single admission bracket containing the command, never a path interval."""
    if session is None or type(session.max_log_delay_ns) is not int or session.max_log_delay_ns < 0:
        return None
    family, device, _ = session.frame_boot
    required = {"WSPRRY_LOG_SCHEMA": "wsprry-log/1", "WSPRRY_EVENT": "PI_LOG",
                "WSPRRY_INGRESS": "native", "WSPRRY_ORIGIN_KIND": "pi", "WSPRRY_ORIGIN_ID": device,
                "WSPRRY_ORIGIN_BOOT": session.logger_boot, "_BOOT_ID": session.os_boot,
                "_SYSTEMD_INVOCATION_ID": session.invocation, "_SYSTEMD_UNIT": "wsprrypi.service", "PRIORITY": "7"}
    if family != "pi" or any(not value or row.get(k) != value for k, value in required.items()):
        return None
    message = re.fullmatch(r"\[BandGPIO\] Unified scheduler selector (asserted|deasserted) band ([\w.]+), "
                           r"GPIO ([0-9]+), polarity active (high|low), result ok", row.get("MESSAGE", ""))
    tick = row.get("WSPRRY_ORIGIN_MONOTONIC_NS", "")
    if message is None or not re.fullmatch(r"[0-9]{1,20}", tick):
        return None
    asserted, band_name, pin, polarity = message.groups()
    # Fixtures cover the same two bands as spot_rules.band(). An unmatched band stays open.
    bands = {"20m": 14, "80m": 3}
    if band_name not in bands:
        return None
    earliest, latest = int(tick) - session.max_log_delay_ns, int(tick)
    overlaps = set()
    contained = set()
    for frame in frames:
        if frame.boot != session.frame_boot or frame.band not in (None, bands[band_name]):
            continue
        first, end = frame.admitted_mono, frame.end_mono
        if (end is None or earliest < end) and (first is None or first <= latest):
            overlaps.add(frame.key)
            if first is not None and end is not None and first <= earliest and latest < end and frame.band is not None:
                contained.add(frame.key)
    if len(overlaps) == 1 and overlaps == contained:
        level = (asserted == "asserted") == (polarity == "high")
        return contained.pop(), int(pin), level
    return None


def gpio_clock_parent(frame):
    """Read per-frame GPIO backend provenance from an already accepted native completion."""
    if frame.key[0] == "pi":
        context = json.loads(frame.completion_body)["context"]
        if context["backend"] in ("rp1_gpclk", "rpi_gpio") and context["trust"] == "local_execution_owner":
            gpio = known(known(context, "correction") or {}, "committed_gpio")
            return known(gpio or {}, "parent")
    return None


def pico_context(frame, document, *, max_sample_age_ns=None):
    """Read relevant fields of a retained, validated control response for the same boot."""
    target = document.get("target", {})
    if (frame.key[0] != "pico" or target.get("scope") != "member"
            or (target.get("device_id"), target.get("boot_id")) != frame.boot[1:]):
        return {}
    if document.get("schema") != "si5351":
        return {}
    result = {}
    active = document.get("boot_active")
    if active:
        result["configured_input"] = active["reference_source"]
    sample = (document.get("runtime") or {}).get("reference_measurement")
    if sample and frame.start_mono is not None and type(max_sample_age_ns) is int and max_sample_age_ns >= 0:
        start, end, error = (int(sample[k]) for k in ("start_raw_ns", "observed_raw_ns", "endpoint_uncertainty_ns"))
        if (0 <= error < end - start and end - start == int(sample["duration_ns"])
                and int(sample["plan_generation"]) > 0 and end + error <= frame.start_mono
                and frame.start_mono - (end - error) <= max_sample_age_ns):
            result["preceding_loopback"] = (start, end, sample["plan_generation"], sample["observed_millihz"])
    return result


def prepared_gps_correction(frames, document):
    """Use a unique retained completion for the exact job, including its device and boot."""
    target = document.get("target", {})
    if document.get("schema") != "rf-calibration" or target.get("scope") != "member":
        return None
    selection = document["selection"]
    prepared = selection.get("prepared_input")
    if selection.get("prepared_source") != "gps" or not prepared or selection.get("prepared_ppb") is None:
        return None
    boot = ("pico", target.get("device_id"), target.get("boot_id"))
    matches = {f.key for f in frames if f.boot == boot and json.loads(f.completion_body)["job"] == prepared["job_id"]}
    if len(matches) == 1:
        return matches.pop(), selection["prepared_ppb"], int(prepared["selected_raw_ns"])
    return None


def preceding_usb_count(frame, row, collector, profile, max_age_ns):
    """One retained counter reading can be ordered against launch without computing a frequency."""
    if frame.key[0] != "pico" or frame.start_mono is None or type(max_age_ns) is not int or max_age_ns < 0:
        return None
    required = {"_SYSTEMD_UNIT": "wsprrypi.service", "SYSLOG_IDENTIFIER": "wsprrypico",
                "WSPRRY_LOG_SCHEMA": "wsprry-log/1", "WSPRRY_INGRESS": "usb", "WSPRRY_ORIGIN_KIND": "pico",
                "WSPRRY_EVENT": "GPS_COUNT", "WSPRRY_COLLECTOR_ID": collector, "WSPRRY_PROFILE_ID": profile,
                "WSPRRY_ORIGIN_ID": frame.key[1], "WSPRRY_ORIGIN_BOOT": frame.key[2]}
    if any(not value or row.get(k) != value for k, value in required.items()):
        return None
    parsed = re.fullmatch(r"seq=([0-9]{1,20}) coherent=1 edges=([0-9]{1,20}) raw_ns=([0-9]{1,20}) "
                          r"error_ns=([0-9]{1,20}) plan=([0-9]{1,20}) capture=([0-9]{1,20})", row.get("MESSAGE", ""))
    if parsed:
        seq, edges, tick, error, plan, capture = map(int, parsed.groups())
        if (min(seq, tick, plan, capture) > 0 and max(seq, edges, tick, error, plan, capture) < 2**64
                and frame.start_mono - max_age_ns <= tick - error <= tick + error <= frame.start_mono):
            return tick, edges, plan, capture
    return None
