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
        desc["executor_id"] == pi
        and desc["pico"]["state"] == desc["sources"][-1]["state"]
    )
    obs.check_native_window(desc)
    watermark = None
    if lane == "native":
        start, head = desc["window"]["oldest_start"], desc["window"]["head"]
        snap = obs.validate(exchange("snapshot"), "snapshot")
        obs.check_native_window(snap)
        check(snap["stream"] == desc["stream"])
        check(position(lane, snap["window"]["head"])[1] >= position(lane, head)[1])
        head = snap["window"]["head"]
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
        check(start == "01." + pico["incarnation"] + ".0")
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
    doc = obs.validate(
        exchange("read" if native else "read_pico", cursor),
        "page" if native else "pico_page",
    )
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
    return {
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
            "producer_boot": boot,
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
        "v pi lane after policy start next head reason baseline watermark coverage items",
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
    check(scope == s == h and start <= end <= head and end - start <= 32)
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
    check(
        isinstance(items, list) and len(items) == end - start and (items or end == head)
    )
    for n, item in enumerate(items, start + 1):
        fields(item, "position row")
        check(item["position"] == token(lane, scope, n))
        if item["row"] is not None:
            check_row(pi, lane, item["position"], item["row"])
