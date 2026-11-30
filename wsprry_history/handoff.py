"""Bounded Insights IPC and durable-delivery record formats, independent of the producer."""

import hashlib
import json
import re
import socket
import struct
import time

from . import observation as obs

HELPER_BYTES = 256 * 1024
BATCH_BYTES = 256 * 1024
MAX_ITEMS = 256
ID = re.compile("[0-9a-f]{32}")
HASH = re.compile("[0-9a-f]{64}")
LANES = ("native", "pico")
REASONS = ("initial", "retained", "reset", "expired", "policy_change")
BASELINES = ("ready", "publication_pending", "baseline_uncertain", "receipt_store")
PARTS = {
    name: obs.StrictValidator({"$ref": "#/$defs/" + name, "$defs": obs.SCHEMA["$defs"]})
    for name in (
        "position",
        "remotePosition",
        "stream",
        "record",
        "remoteRecord",
        "coverage",
    )
}


def encode(document):
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def digest(document):
    return hashlib.sha256(encode(document)).hexdigest()


def fields(doc, names):
    if not isinstance(doc, dict) or doc.keys() != set(names.split()):
        raise ValueError("invalid Insights envelope")


def check(condition):
    if not condition:
        raise ValueError("invalid Insights field or binding")


def identifier(value):
    check(isinstance(value, str) and ID.fullmatch(value))
    return value


def fragment(name, value):
    check(PARTS[name].is_valid(value))


def position(lane, token):
    check(lane in LANES)
    fragment("position" if lane == "native" else "remotePosition", token)
    return obs.position_order(token)


def token(lane, scope, n):
    return f"{scope}.{n:016x}" if lane == "native" else f"{scope}.{n}"


def framed(sock, maximum, deadline):
    def read(n):
        buf = bytearray()
        while len(buf) < n:
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise TimeoutError("IPC deadline")
            sock.settimeout(seconds)
            part = sock.recv(n - len(buf))
            if not part:
                raise ValueError("incomplete IPC frame")
            buf.extend(part)
        return bytes(buf)

    size = struct.unpack("!I", read(4))[0]
    check(0 < size <= maximum - 4)
    data = read(size)
    sock.settimeout(max(0.001, deadline - time.monotonic()))
    check(not sock.recv(1) and time.monotonic() < deadline)
    return obs.load(data)


def send(sock, doc, maximum, deadline):
    data = encode(doc)
    check(len(data) + 4 <= maximum and time.monotonic() < deadline)
    sock.settimeout(max(0.001, deadline - time.monotonic()))
    sock.sendall(struct.pack("!I", len(data)) + data)
    sock.shutdown(socket.SHUT_WR)


def enrolled(config):
    fields(config, "pi assignments")
    identifier(config["pi"])
    pairs = config["assignments"]
    check(isinstance(pairs, list) and len(pairs) <= 64)
    for item in pairs:
        fields(item, "pico assignment epoch")
        identifier(item["pico"])
        identifier(item["assignment"])
        check(
            isinstance(item["epoch"], str)
            and re.fullmatch("[1-9][0-9]{0,19}", item["epoch"])
            and int(item["epoch"]) < 2**64
        )
    return {(r["pico"], r["assignment"], r["epoch"]) for r in pairs}


def read_page(config, request, exchange=obs.request):
    """Only the reader holds the producer socket. Every client operation reads one bounded page."""
    roster = enrolled(config)
    fields(request, "v lane after policy")
    lane, after, old_policy = request["lane"], request["after"], request["policy"]
    check(type(request["v"]) is int and request["v"] == 1 and lane in LANES)
    check(
        (after is None and old_policy is None)
        or (
            isinstance(old_policy, str)
            and HASH.fullmatch(old_policy)
            and position(lane, after)
        )
    )
    policy = digest(config)
    pi = config["pi"]
    desc = obs.validate(exchange("describe"), "descriptor")
    check(
        desc["executor_id"] == pi == desc["stream"]["executor_id"]
        and desc["pico"]["state"] == desc["sources"][-1]["state"]
    )
    obs.check_native_window(desc)
    watermark = None
    if lane == "native":
        start, head = desc["window"]["oldest_start"], desc["window"]["head"]
        snap = obs.validate(exchange("snapshot"), "snapshot")
        sample = obs.window_sample(snap,pi,True)
        obs.check_progress(obs.window_sample(desc,pi,True),sample)
        check(snap["stream"] == desc["stream"])
        check(position(lane, snap["window"]["head"])[1] >= position(lane, head)[1])
        start, head = snap["window"]["oldest_start"], snap["window"]["head"]
        for active in snap.get("active", []):
            obs.check_context(active["context"], pi)
        baseline = snap.get("reason", snap["state"])
        if baseline == "ready":
            watermark = snap["window"]["head"]
    else:
        pico = desc["pico"]
        if pico["state"] != "available":
            raise ValueError("receipt store unavailable")
        start, head = pico["origin"], pico["head"]
        check(obs.pico_coordinates(pico, pi)[0] == "01." + pico["incarnation"])
        sample = obs.window_sample(pico,pi,False)
        baseline = "receipt_store"

    scope, oldest = position(lane, start)
    head_scope, high = position(lane, head)
    check(scope == head_scope and oldest <= high)
    reason, cursor = "initial", start
    if after is not None:
        prev_scope, n = position(lane, after)
        if old_policy != policy:
            reason = "policy_change"
        elif prev_scope != scope:
            reason = "reset"
        elif n < oldest:
            reason = "expired"
        else:
            check(n <= high)
            reason, cursor = "retained", after
    native = lane == "native"
    if reason in ("initial", "expired", "retained"):
        cursor = after or token(lane, scope, 0)
    doc = obs.validate(
        exchange("read" if native else "read_pico", cursor),
        *(("page", "resync") if native else ("pico_page",)),
    )
    obs.check_progress(sample,obs.window_sample(doc if native else doc["pico"],pi,native))
    if doc["kind"] == "resync" or (not native and doc["pico"]["state"] == "expired"):
        if native:
            actual_scope, previous, floor = obs.native_expiry(doc, pi, cursor)
            start, actual_head = doc["window"]["oldest_start"], doc["window"]["head"]
            high_ordinal = position(lane,actual_head)[1]
        else:
            part = doc["pico"]
            actual_scope, previous, floor = obs.pico_expiry(doc, pi, cursor)
            start, actual_head = part["origin"], part["head"]
            high_ordinal = int(part["head_ordinal"])
        check(actual_scope == scope and position(lane,actual_head)[1] >= high)
        check(reason in ("retained", "expired", "initial"))
        return {
            "v": 1, "pi": pi, "lane": lane, "after": after, "policy": policy,
            "reason": "expired" if after else "initial", "start": start,
            "next": start, "head": actual_head, "baseline": baseline,
            "watermark": watermark, "coverage": doc["coverage"] if native else None, "items": [],
            "ordinals": [previous, floor, floor, high_ordinal],
        }
    end = obs.check_page(doc, pi, cursor)
    part = doc if native else doc["pico"]
    actual_head = doc["window"]["head"] if native else part["head"]
    check(position(lane, actual_head)[1] >= high and position(lane, end)[0] == scope)
    rows = []
    for r in part["records"]:
        if native:
            pos = token(lane, scope, int(r["seq"]))
            payload = r if r["kind"] != "context" else None
        else:
            pos = r["position"]
            payload = r if (r["pico"], r["assignment"], r["epoch"]) in roster else None
        rows.append({"position": pos, "row": payload})
    reply = {
        "v": 1,
        "pi": pi,
        "lane": lane,
        "after": after,
        "policy": policy,
        "start": cursor,
        "next": end,
        "head": actual_head,
        "reason": reason,
        "baseline": baseline,
        "watermark": watermark,
        "coverage": doc["coverage"] if native else None,
        "items": rows,
    }

    if native:
        first = position(lane,cursor)[1]
        reply["ordinals"] = [first, first, position(lane,end)[1], position(lane,actual_head)[1]]
    else:
        reply["ordinals"] = [int(part["after_ordinal"]), int(part["after_ordinal"]),
                             int(part["next_ordinal"]), int(part["head_ordinal"])]
    return reply


def check_row(pi, lane, pos, row):
    scope, n = position(lane, pos)
    check(n > 0)
    fragment("record" if lane == "native" else "remoteRecord", row)
    check(len(encode(row)) <= 16384)
    if lane == "native":
        check(int(row["seq"]) == n)
        ctx = row.get("context") or row.get("terminal", {}).get("context")
        if ctx:
            obs.check_context(ctx, pi)
        _, policy, boot, epoch = scope.split(".")
        stream = {
            "policy": int(policy, 16),
            "incarnation": boot,
            "executor_id": pi,
            "stream_epoch": epoch,
        }
        fragment("stream", stream)
        return stream
    check(row["position"] == pos and row["pi"] == pi)
    if row["kind"] == "completion":
        obs.check_pico_terminal(row["completion"])
    elif row["kind"] == "gap":
        previous = 0
        for low, high in row["gap"]["missing_at_receipt"] or ():
            check(previous < int(low) <= int(high))
            previous = int(high)
    return None


def validate_page(reply, pi, lane, after, policy):
    fields(
        reply,
        "v pi lane after policy start next head reason baseline watermark coverage items ordinals",
    )
    check(
        type(reply["v"]) is int
        and reply["v"] == 1
        and (reply["pi"], reply["lane"], reply["after"]) == (pi, lane, after)
    )
    check(isinstance(reply["policy"], str) and HASH.fullmatch(reply["policy"]))
    scope, start = position(lane, reply["start"])
    s, end = position(lane, reply["next"])
    h, head = position(lane, reply["head"])
    check(scope == s == h and start <= end <= head)
    reason = reply["reason"]
    if after is None:
        check(reason == "initial")
    elif policy != reply["policy"]:
        check(reason == "policy_change")
    else:
        old, n = position(lane, after)
        check(
            reason
            == ("reset" if old != scope else "expired" if n < start else "retained")
        )
        if reason == "retained":
            check(reply["start"] == after)
    if lane == "native":
        fragment("coverage", reply["coverage"])
        check(reply["baseline"] in BASELINES[:3])
        if reply["baseline"] == "ready":
            water_scope, watermark = position(lane, reply["watermark"])
            check(water_scope == scope and watermark <= head)
        else:
            check(reply["watermark"] is None)
    else:
        check(
            reply["coverage"] is None
            and reply["watermark"] is None
            and reply["baseline"] == "receipt_store"
        )
    items = reply["items"]
    check(isinstance(items, list) and len(items) <= 32)
    ordinals = reply["ordinals"]
    check(isinstance(ordinals, list) and len(ordinals) == 4
          and all(type(n) is int and 0 <= n <= 2**63-1 for n in ordinals))
    previous, first, following, high = ordinals
    check(previous <= first <= following <= high <= head and following-first == len(items))
    base = 0 if after is None else position(lane, after)[1]
    boundary = first > previous
    if boundary:
        check(reason in ("initial", "expired") and not items and end == start
              and first-previous <= start-base and previous <= base)
    else:
        check(reason != "expired" and (reason != "initial" or start == first == 0))
    check(first <= start and following-first <= end-start and high-following <= head-end
          and (end == head) == (following == high) and (items or end == head or boundary))
    if lane == "native":
        check((first, following, high) == (start, end, head))
        if boundary:
            check(previous == base)
    previous_position = start
    for n, item in enumerate(items, start + 1):
        fields(item, "position row")
        binding, point = position(lane, item["position"])
        check(binding == scope and previous_position < point <= end)
        check(lane != "native" or point == n)
        previous_position = point
        if item["row"] is not None:
            check_row(pi, lane, item["position"], item["row"])
    check(previous_position == end)
