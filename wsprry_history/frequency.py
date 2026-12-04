"""Receiver-balanced WSPR diagnostics and conditional manual-setting analysis."""

import json
from collections import defaultdict
from decimal import ROUND_HALF_EVEN, Decimal
from hashlib import sha256
from statistics import median

D = Decimal
NHZ = D(10**9)
PPM = D(10**6)
TONE_ZERO = D("2.197265625")
DURATION = D("110.592")
VERSION = "consensus/2"
MAX_SPAN = 86400
MIN_SPAN = 7200
MAX_AGE = 1800
MAX_ROWS = 4096
SETTINGS = {
    "pico-gpio": ("manual_correction_ppb", "pico-direct-divisor-v1"),
    "pico-si5351": ("si5351.manual_correction_ppb", "pico-si5351-divisor-v1"),
}


def num(value):
    return D(str(value))


def reject(row):
    report, raw = row["report"], row["raw_report"]
    if not report:
        return row["unavailable"] or "no candidate report"
    if report["source"] == "wd" and report.get("frequency_mhz") is None:
        return "fractional frequency unavailable"
    if not raw:
        return "raw revision unavailable"
    if report["independent_key"] != row["candidate"]["key"] or report["disputed"]:
        return report["reason"]
    if report.get("replica_assignment_disputed"):
        return "replica assignments disagree"
    if len(row["conventions"] or []) != 1:
        return "decoder convention missing or disputed"
    conv = row["conventions"][0]
    bind = row["binding"]
    first = (
        num(bind["observed_start"]) - num(bind["utc_error_s"]) if bind else row["cycle"]
    )
    last = (
        num(bind["observed_start"]) + num(bind["utc_error_s"]) + DURATION
        if bind
        else row["cycle"] + D("119.999999999")
    )
    if conv["first_slot"] > first or last >= conv["until_slot"]:
        return "decoder convention does not cover the frame"
    if report["overlap"] == "verified replica" and report["source"] == "live":
        return "verified replica represented by extended report"
    return None


def observation(row):
    report = row["report"] or {}
    point = {
        "frame": row["frame_id"],
        "slot": row["cycle"],
        "band": row["band"],
        "run": row["run_id"],
        "matcher": row["matcher"],
        "key": report.get("report_key"),
        "revision": report.get("revision"),
        "source": report.get("source"),
        "coverage": row["coverage"],
        "reporter": report.get("receiver"),
        "locator": report.get("receiver_locator"),
        "inside": (row["candidate"] or {}).get("within"),
        "blockers": report.get("coverage_blockers", []),
        "decision": report.get("status"),
        "pre_filter": report.get("pre_filter"),
        "post_filter": report.get("post_filter"),
        "rejected": reject(row),
    }
    if report.get("credit"):
        point["credit"] = report["credit"]
    if point["rejected"]:
        return point
    (convention,) = row["conventions"]
    center = row["nominal_nhz"] / NHZ
    target = center - (TONE_ZERO if convention["basis"] == "tone-zero" else 0)
    reported = (
        num(report["frequency_mhz"]) * PPM
        if report["source"] == "wd"
        else num(report["hz"])
    )
    residual = reported - target
    roster = row["receivers"] or []
    device = roster[0]["device"] if len(roster) == 1 else None
    # Ordinary reports have no independently identified device. Keep their
    # reporting callsign, locator and decoder together as one diagnostic path.
    path = (
        ("device", device)
        if device
        else (
            "reporter",
            report["receiver"],
            report["receiver_locator"],
            row["raw_report"]["version"],
        )
    )
    if not device and report["source"] == "wd":
        path = ("reported receiver", report["receiver"], report.get("device"), report["receiver_locator"], row["raw_report"]["version"])
    binding, epoch = row["binding"], row["epoch_info"]
    stable_epoch = None
    if binding and epoch and not row["epoch_conflict"]:
        start = num(binding["observed_start"])
        error = num(binding["utc_error_s"])
        if max(
            epoch["first_slot"], row["cycle"]
        ) <= start - error and start + error + DURATION < min(
            epoch["until_slot"], row["cycle"] + 120
        ):
            stable_epoch = epoch["epoch"]
    # Count physical devices once within a frame, then split trends on dated
    # receiver, decoder, path, or reference changes even when the device persists.
    configuration = [
        point["source"],
        point["reporter"],
        point["locator"],
        row["raw_report"]["version"],
        convention,
        roster,
        row["refs"] or [],
    ]
    revision = sha256(
        json.dumps(configuration, sort_keys=True, default=str).encode()
    ).hexdigest()
    point.update(
        hz=residual,
        ppm=residual * PPM / center,
        center=center,
        reported=reported,
        target_hz=target,
        requested_tones_nhz=[
            row["nominal_nhz"] + (2 * k - 3) * D("732421875") for k in range(4)
        ],
        realized_tones_nhz=(row["binding"] or {}).get("realized_tones_nhz"),
        basis=convention["basis"],
        quantum=num(convention["quantum_hz"]),
        path=path,
        epoch=stable_epoch,
        receiver_revision=revision,
        device=device,
        overlap=report["overlap"],
        decoder=row["raw_report"]["version"],
        pooled=not (report["overlap"] == "unresolved" and report["source"] == "live"),
    )
    return point


def diagnostics(points):
    frames = defaultdict(lambda: defaultdict(list))
    for p in points:
        if not p["rejected"] and p["pooled"]:
            frames[p["frame"]][p["path"]].append(p)
    summaries, groups = [], defaultdict(list)
    for frame, paths in frames.items():
        first = next(iter(paths.values()))[0]
        values = [median(p["hz"] for p in items) for items in paths.values()]
        estimate = median(values)
        cohort = tuple(
            sorted(
                {
                    (p["path"], p["receiver_revision"])
                    for items in paths.values()
                    for p in items
                }
            )
        )
        summary = {
            "frame": frame,
            "slot": first["slot"],
            "band": first["band"],
            "epoch": first["epoch"],
            "cohort": cohort,
            "coverage": first["coverage"],
            "receivers": len(values),
            "reports": sum(map(len, paths.values())),
            "hz": estimate,
            "ppm": estimate * PPM / first["center"],
            "minimum": min(values),
            "maximum": max(values),
            "mad": median(abs(v - estimate) for v in values),
        }
        summaries.append(summary)
        if first["epoch"]:
            groups[(first["epoch"], first["band"], cohort)].append(summary)
    trends = []
    for (epoch, band, cohort), items in groups.items():
        ordered = sorted(items, key=lambda r: r["slot"])
        trends.append(
            {
                "epoch": epoch,
                "band": band,
                "cohort": cohort,
                "frames": len(items),
                "first": ordered[0]["slot"],
                "last": ordered[-1]["slot"],
                "median_hz": median(r["hz"] for r in items),
                "change_hz": ordered[-1]["hz"] - ordered[0]["hz"]
                if len(items) > 1
                else None,
            }
        )
    return summaries, trends


def summarize_band(rows, points, band, epoch, method, now):
    """Use two fixed references on common frames. Carry worst-case bounds without averaging down."""
    failures = set()
    ref_a, ref_b, third = (method[k] for k in ("ref_a", "ref_b", "corroborator"))
    samples = defaultdict(lambda: defaultdict(list))
    for r, p in zip(rows, points):
        if r["band"] != band:
            continue
        if (
            p["rejected"]
            and any(
                dev["device"] in (ref_a, ref_b, third) for dev in r["receivers"] or []
            )
            and (
                (r["report"] or {}).get("overlap") != "verified replica"
                or (r["report"] or {}).get("source") != "live"
            )
        ):
            failures.add("selected receiver has rejected evidence")
        if p["rejected"] or p["device"] not in (ref_a, ref_b, third):
            continue
        bind, term = r["binding"], r["wspr_frame"]
        if (
            not bind
            or r["epoch_conflict"]
            or r["epoch_info"] != epoch
            or not term
            or term.get("type") != 1
            or term.get("count") != 1
        ):
            failures.add("single-frame Type 1 execution binding missing or changed")
            continue
        lo = num(bind["observed_start"]) - num(bind["utc_error_s"])
        hi = num(bind["observed_start"]) + num(bind["utc_error_s"]) + DURATION
        roster, conv = r["receivers"][0], r["conventions"][0]
        if not (
            lo <= now
            and hi <= now
            and int(r["cycle"]) <= lo
            and hi < r["cycle"] + 120
            and max(
                epoch["first_slot"],
                roster["valid_from"],
                conv["first_slot"],
                method["approved_from"],
            )
            <= lo
            and hi
            < min(
                epoch["until_slot"],
                roster["valid_until"],
                conv["until_slot"],
                method["approved_until"],
            )
        ):
            failures.add("execution time or dated evidence does not cover frame")
            continue
        if (
            r["assignments"] != [epoch["assignment"]]
            or r["placement_nhz"] is None
            or r["dial_nhz"] is None
            or r["nominal_nhz"] != r["dial_nhz"] + 1500 * NHZ + r["placement_nhz"]
        ):
            failures.add("assignment or accepted frequency chain unavailable")
            continue
        if p["overlap"] == "unresolved":
            failures.add("unresolved receiver overlap")
            continue
        realized = p["realized_tones_nhz"]
        if realized and any(
            abs(num(v) - t) > num(bind["realization_bound_hz"]) * NHZ
            for v, t in zip(realized, p["requested_tones_nhz"])
        ):
            failures.add("realization disagrees with the documented bound")
            continue
        ref = None
        if p["device"] != third:
            refs = r["refs"] or []
            if (
                len(refs) != 1
                or refs[0]["state"] != "verified"
                or refs[0]["lock_state"] not in ("locked", "qualified_holdover")
                or refs[0]["uncertainty_hz"] is None
                or not refs[0]["valid_from"] <= lo
                or hi >= refs[0]["valid_until"]
            ):
                failures.add("reference chain, lock, or holdover unavailable")
                continue
            ref = refs[0]
        samples[p["frame"]][p["device"]].append((p, ref, bind, lo, hi, conv, roster))
    common = []
    for frame, group in samples.items():
        if not (ref_a in group and ref_b in group):
            continue
        if any(len(items) != 1 for items in group.values()):
            failures.add("multiple distinct reports from one device on a frame")
            continue
        a, b = group[ref_a][0], group[ref_b][0]
        if a[1]["reference_id"] == b[1]["reference_id"]:
            failures.add("reference systems share a frequency chain")
            continue
        common.append((frame, a, b, group.get(third, [None])[0]))
    common.sort(key=lambda item: item[1][0]["slot"])
    result = {
        "common_frames": len(common),
        "band": band,
        "reference_devices": [ref_a, ref_b],
        "corroborator": third,
    }
    if len(common) < 12:
        failures.add("fewer than 12 common reference frames")
        return result, failures
    if common[-1][1][3] - (common[0][1][4] - DURATION) < MIN_SPAN:
        failures.add("common frame span below two hours")
    latest = common[-1][1][3]
    if now - latest > MAX_AGE or now - common[0][1][3] > MAX_SPAN:
        failures.add("reference frames stale")
    # Split chronologically, then use one vote per reference per frame.
    values = [[c[i][0]["hz"] for c in common] for i in (1, 2)]
    ref_values = list(map(median, values))
    middle = [(a + b) / 2 for a, b in zip(*values)]
    estimate = median(middle)
    half = len(middle) // 2
    blocks = [median(middle[:half]), median(middle[half:])]
    chains = [{c[i][1]["reference_id"] for c in common} for i in (1, 2)]
    if any(len(chain) != 1 for chain in chains) or chains[0] & chains[1]:
        failures.add("reference hardware changed or shared")
    if any(
        len(
            {
                (
                    c[i][0]["decoder"],
                    c[i][0]["basis"],
                    c[i][0]["quantum"],
                    c[i][0]["locator"],
                    c[i][1]["evidence"],
                    c[i][6]["evidence"],
                    c[i][5]["evidence"],
                )
                for c in common
            }
        )
        != 1
        for i in (1, 2)
    ):
        failures.add("reference configuration or decoder cohort changed")
    components = {
        "reference": max(
            num(c[i][1]["uncertainty_hz"]) for c in common for i in (1, 2)
        ),
        "quantization": max(c[i][0]["quantum"] / 2 for c in common for i in (1, 2)),
        "realization": max(num(c[1][2]["realization_bound_hz"]) for c in common),
        "propagation": num(method["path_bound_hz"]),
        "variability": max(abs(v - estimate) for vs in values for v in vs),
    }
    uncertainty = sum(components.values())
    # Mutual consistency uses independent input allowances, before observed spread.
    pair_bound = (
        sum(
            max(num(c[i][1]["uncertainty_hz"]) + c[i][0]["quantum"] / 2 for c in common)
            for i in (1, 2)
        )
        + 2 * components["propagation"]
    )
    if abs(ref_values[0] - ref_values[1]) > min(D(1), pair_bound):
        failures.add("reference estimates disagree")
    if abs(blocks[0] - blocks[1]) > min(D(1), pair_bound):
        failures.add("frequency changing across chronological blocks")
    corroboration = [
        (c[3][0]["hz"] - m) if c[3] else None for c, m in zip(common, middle)
    ]
    if any(
        sum(v is not None for v in block) < 3
        for block in (corroboration[:half], corroboration[half:])
    ):
        failures.add("corroborator lacks overlap in both blocks")
    if any(
        v is not None and abs(v) > max(D(1), 2 * uncertainty) for v in corroboration
    ):
        failures.add("corroborator conflict needs independent resolution")
    if uncertainty > 1:
        failures.add("systematic and empirical allowance exceeds 1 Hz")
    # Normalize each observed center before combining across placements.
    ppm = median(m * PPM / c[1][0]["center"] for m, c in zip(middle, common))
    earliest_expiry = min(
        min(c[i][1]["valid_until"], c[i][5]["until_slot"], c[i][6]["valid_until"])
        for c in common
        for i in (1, 2)
    )
    earliest_expiry = (
        min(
            earliest_expiry,
            *(
                min(c[3][5]["until_slot"], c[3][6]["valid_until"])
                for c in common
                if c[3]
            ),
        )
        if any(c[3] for c in common)
        else earliest_expiry
    )
    result.update(
        hz=estimate,
        ppm=ppm,
        center=median(c[1][0]["center"] for c in common),
        u_hz=uncertainty,
        u_ppm=max(uncertainty * PPM / c[1][0]["center"] for c in common),
        components=components,
        blocks=blocks,
        reference_estimates=ref_values,
        frame_offsets=[(c[1][0]["center"], m) for c, m in zip(common, middle)],
        frames=[c[0] for c in common],
        corroborating_frames=sum(v is not None for v in corroboration),
        latest=latest,
        expires=earliest_expiry,
        chains=[sorted(x) for x in chains],
    )
    return result, failures


def analyze(rows, confirmation, now, *, superseded=False, previous=None):
    points = [observation(r) for r in rows]
    summaries, trends = diagnostics(points)
    result = {
        "estimator": VERSION,
        "points": points,
        "frames": summaries,
        "trends": trends,
        "bands": {},
        "suggestion": None,
        "evaluation": None,
    }
    reasons = set()
    inputs = [r for r in rows if r["band"] in (7, 14)]
    epochs = {r["epoch_info"]["epoch"] for r in inputs if r["epoch_info"]}
    epoch = next((r["epoch_info"] for r in inputs if r["epoch_info"]), None)
    if not inputs or any(not r["epoch_info"] for r in inputs) or len(epochs) != 1:
        reasons.add("missing or changing execution-bound settings epoch")
    if any(r["unavailable"] for r in inputs):
        reasons.add("incomplete or pending matcher evidence")
    method = next((r["method"] for r in inputs if r["method"]), None)
    if not method:
        reasons.add("no approved backend uncertainty and correction method")
    if (
        not epoch
        or not confirmation
        or confirmation["epoch"] != epoch["epoch"]
        or not (
            now - MAX_AGE
            <= confirmation["confirmed_at"]
            <= now
            < confirmation["valid_until"]
        )
    ):
        reasons.add("current execution baseline unconfirmed or stale")
    if superseded:
        reasons.add("later execution, boot, or assignment lacks matching baseline")
    if epoch and (
        not epoch["executor_key"].startswith("pico.")
        or epoch["backend"] not in SETTINGS
        or not epoch["stationary"]
        or epoch["correction_mode"] != "fixed-manual"
        or epoch["reference_mode"] != "crystal"
    ):
        reasons.add("unsupported backend, reference, motion, or correction mode")
    if (
        epoch
        and method
        and (
            epoch["backend"] not in SETTINGS
            or method["mapping"] != SETTINGS[epoch["backend"]][1]
        )
    ):
        reasons.add("unverified backend setting mapping")
    expiry = now + 3600
    if epoch and method:
        for band in (14, 7):
            stats, errors = summarize_band(
                inputs,
                [p for r, p in zip(rows, points) if r["band"] in (7, 14)],
                band,
                epoch,
                method,
                now,
            )
            result["bands"][str(band)] = stats
            reasons.update(f"{band} MHz: {s}" for s in errors)
            expiry = min(expiry, stats.get("expires", expiry))
        expiry = min(expiry, epoch["until_slot"], method["approved_until"])
    if confirmation:
        expiry = min(
            expiry, confirmation["valid_until"], confirmation["confirmed_at"] + MAX_AGE
        )
    if expiry <= now:
        reasons.add("baseline or qualification expired")
    result.update(epoch=epoch, method=method, confirmation=confirmation, expires=expiry)
    if not reasons:
        primary, check = result["bands"]["14"], result["bands"]["7"]
        if confirmation["confirmed_at"] < max(primary["latest"], check["latest"]):
            reasons.add("baseline confirmation predates latest qualified frame")
        if (
            primary["chains"] != check["chains"]
            or abs(primary["ppm"] - check["ppm"]) > primary["u_ppm"] + check["u_ppm"]
        ):
            reasons.add("40 m cross-check inconsistent in ppm")
        if previous is not None:
            suggestion = previous.get("suggestion") or {}
            if (
                not suggestion
                or previous["epoch"]["epoch"] == epoch["epoch"]
                or previous["epoch"]["executor_key"] != epoch["executor_key"]
                or any(
                    previous["epoch"][k] != epoch[k]
                    for k in ("backend", "profile", "oscillator", "assignment")
                )
                or previous["method"] != method
                or previous["bands"]["14"]["chains"] != primary["chains"]
                or suggestion.get("result_ppb") != epoch["manual_ppb"]
                or max(previous["until_slot"], previous["generated"])
                > epoch["first_slot"]
                or epoch["first_slot"] >= previous["expires"]
                or any(
                    set(previous["bands"][k]["frames"])
                    & set(result["bands"][k]["frames"])
                    for k in ("7", "14")
                )
            ):
                reasons.add(
                    "independent applied-change epoch or fitting evidence unavailable"
                )
            if not reasons:
                result["evaluation"] = {
                    "prior_hz": previous["bands"]["14"]["hz"],
                    "observed_hz": primary["hz"],
                    "u_hz": primary["u_hz"],
                    "improvement_hz": abs(num(previous["bands"]["14"]["hz"]))
                    - abs(primary["hz"]),
                }
        elif primary["hz"] * check["hz"] <= 0 or abs(check["hz"]) <= check["u_hz"]:
            reasons.add("40 m does not independently support correction direction")
        elif abs(primary["hz"]) < 2 or abs(primary["hz"]) <= 2 * primary["u_hz"]:
            reasons.add("20 m offset below magnitude or strict twice-uncertainty gate")
        elif not reasons:
            base = epoch["manual_ppb"]
            step = method["step_ppb"]
            new = (
                int(
                    (
                        (base + (NHZ + base) * primary["ppm"] / PPM) / step
                    ).to_integral_value(rounding=ROUND_HALF_EVEN)
                )
                * step
            )
            change = new - base
            after = (
                (primary["center"] + primary["hz"]) * (NHZ + base) / (NHZ + new)
                - primary["center"]
                if abs(new) <= 100000
                else None
            )
            gains = (
                [
                    abs(v) - abs((f + v) * (NHZ + base) / (NHZ + new) - f)
                    for f, v in primary["frame_offsets"]
                ]
                if after is not None
                else []
            )
            if (
                abs(change) > method["max_delta_ppb"]
                or after is None
                or min(gains) <= 2 * primary["u_hz"]
            ):
                reasons.add(
                    "rounded change exceeds limits or lacks defensible improvement"
                )
            else:
                result["suggestion"] = {
                    "setting": SETTINGS[epoch["backend"]][0],
                    "units": "ppb",
                    "baseline_ppb": base,
                    "delta_ppb": change,
                    "result_ppb": new,
                    "predicted_residual_hz": after,
                    "minimum_predicted_gain_hz": min(gains),
                    "confirmed_at": confirmation["confirmed_at"],
                    "expires": expiry,
                }
    result["reasons"] = sorted(reasons)
    return result
