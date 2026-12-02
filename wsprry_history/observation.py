"""Read the opt-in local WsprryPi major-1 observation socket or its trusted page export."""

import errno
import grp
import json
import math
import os
import pwd
import re
import socket
import stat
import struct
import sys
import time
from contextlib import ExitStack, contextmanager
from itertools import pairwise
from pathlib import Path

from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import ValidationError

CONTRACT = "wsprrypi.history-observation"
DIRECTORY = Path("/run/wsprrypi-observation")
MAX_BODY = 131072 - 4
SCHEMA = json.loads(Path(__file__).with_name("contract-1.schema.json").read_bytes())


# Cursor and execution keys use the producer's integer representation.
def strict_keyword(keyword):
    original = Draft202012Validator.VALIDATORS[keyword]

    def check(validator, constraint, instance, schema):
        values = constraint if keyword == "enum" else [constraint]
        if isinstance(instance, float) and any(type(v) is int and instance == v for v in values):
            yield ValidationError("expected a JSON integer")
        else:
            yield from original(validator, constraint, instance, schema)

    return check


def maximum_decimal(validator, maximum, value, schema):
    # The producer expresses uint64 fields as canonical decimal strings.
    if isinstance(value, str) and (len(value), value) > (len(maximum), maximum):
        yield ValidationError("decimal field exceeds producer range")


StrictValidator = validators.extend(
    Draft202012Validator,
    validators={
        "const": strict_keyword("const"),
        "enum": strict_keyword("enum"),
        "x-maximumDecimal": maximum_decimal,
    },
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda _, v: type(v) is int),
)
VALIDATOR = StrictValidator(SCHEMA)


def load(data):
    def unique(pairs):
        result = {}
        for key, val in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key}")
            result[key] = val
        return result

    def invalid_number(token):
        raise ValueError(f"invalid JSON number {token}")

    def finite_float(token):
        number = float(token)
        if not math.isfinite(number):
            raise ValueError("nonfinite JSON number")
        return number

    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=invalid_number,
            parse_float=finite_float,
        )
    except RecursionError as exc:
        raise ValueError("excessive JSON nesting") from exc


# Walk structural tokens in the original UTF-8 so whitespace and escape
# sequences inside a record count toward its wire bound. load() checks syntax.
WIRE_TOKEN = re.compile(rb'"(?:[^"\\]|\\.)*"|[][{}:]', re.DOTALL)


def load_observation(data):
    if len(data) > MAX_BODY:
        raise ValueError("observation response exceeds the wire limit")
    doc = load(data)
    containers = []
    record_start = None
    records_key = False
    for match in WIRE_TOKEN.finditer(data):
        token = match.group()
        if token.startswith(b'"'):
            value = json.loads(token)
            value.encode("utf-8")  # Reject unpaired surrogates after JSON unescaping.
            records_key = value == "records"
        elif token in (b"{", b"["):
            if token == b"{" and containers and containers[-1] == "records":
                record_start = match.start()
            containers.append("records" if token == b"[" and records_key else token)
            records_key = False
            if len(containers) > 16:
                raise ValueError("observation JSON exceeds depth limit")
        elif token in (b"}", b"]"):
            containers.pop()
            if record_start is not None and containers and containers[-1] == "records":
                if match.end() - record_start > 16384:
                    raise ValueError("observation record exceeds the wire limit")
                record_start = None
    return doc


def validate(doc, *kinds):
    if not isinstance(doc, dict) or type(doc.get("major")) is not int or doc["major"] != 1:
        raise ValueError("expected a major-1 observation document")
    if doc.get("kind") not in kinds or doc.get("contract") != CONTRACT:
        raise ValueError(
            f"unexpected observation response {doc.get('kind')!r} ({doc.get('reason', '')})"
        )
    error = next(VALIDATOR.iter_errors(doc), None)
    if error:
        raise ValueError(f"invalid major-1 {doc['kind']} document")
    return doc


def pages(stream):
    while line := stream.readline(MAX_BODY + 2):
        body = line.removesuffix(b"\n")
        if len(body) > MAX_BODY:
            raise ValueError("observation page exceeds the wire limit")
        yield validate(load_observation(body), "page", "pico_page", "resync")


def verify_inode(st, group, mode, is_socket=False):
    correct_type = stat.S_ISSOCK if is_socket else stat.S_ISDIR
    if st.st_uid != 0 or not correct_type(st.st_mode):
        raise ValueError("unexpected observation endpoint owner or file type")
    if mode is None:
        if st.st_mode & 0o022:
            raise ValueError("writable observation socket ancestor")
    elif stat.S_IMODE(st.st_mode) != mode or st.st_gid != group:
        raise ValueError("unexpected observation endpoint group or permissions")


def check_acl(path):
    for acl in ("system.posix_acl_access", "system.posix_acl_default"):
        try:
            os.getxattr(path, acl)
        except OSError as exc:
            if exc.errno not in (errno.ENODATA, errno.ENOTSUP):
                raise
        else:
            raise ValueError("unexpected ACL on observation endpoint")


@contextmanager
def endpoint():
    if (
        not sys.platform.startswith("linux")
        or os.geteuid() != pwd.getpwnam("wsprry-history-reader").pw_uid
    ):
        raise ValueError("capture requires the provisioned Linux wsprry-history-reader account")
    group = grp.getgrnam("wsprry-history-observe").gr_gid
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    with ExitStack() as opened:
        fd = None
        for name in DIRECTORY.parts:
            fd = os.open(name, flags, dir_fd=fd)
            opened.callback(os.close, fd)
            verify_inode(os.fstat(fd), group, 0o750 if name == DIRECTORY.name else None)
            check_acl(fd)
        verify_inode(
            os.stat("producer.sock", dir_fd=fd, follow_symlinks=False), group, 0o660, is_socket=True
        )
        path = f"/proc/self/fd/{fd}/producer.sock"
        check_acl(path)
        yield path


def request(op, position=None):
    doc = {"contract": CONTRACT, "major": 1, "op": op}
    if position is not None:
        doc["position"] = position
    if not VALIDATOR.is_valid(doc):
        raise ValueError("invalid observation request")
    body = json.dumps(doc, separators=(",", ":")).encode()
    if len(body) + 4 > 8192:
        raise ValueError("request is too large")
    with endpoint() as path, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        deadline = time.monotonic() + 5
        sock.settimeout(5)
        sock.connect(str(path))
        if struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != 0:
            raise ValueError("unexpected observation socket peer")
        sock.sendall(struct.pack("!I", len(body)) + body)
        sock.shutdown(socket.SHUT_WR)

        def receive(n):
            out = bytearray()
            while len(out) < n:
                sock.settimeout(max(0.001, deadline - time.monotonic()))
                piece = sock.recv(n - len(out))
                if not piece or time.monotonic() > deadline:
                    raise ValueError("incomplete or timed-out observation response")
                out.extend(piece)
            return bytes(out)

        (length,) = struct.unpack("!I", receive(4))
        if not 0 < length <= MAX_BODY:
            raise ValueError("invalid observation response length")
        body = receive(length)
        sock.settimeout(max(0.001, deadline - time.monotonic()))
        if sock.recv(1):
            raise ValueError("trailing bytes after observation response")
        response = load_observation(body)
        if time.monotonic() > deadline:
            raise ValueError("timed-out observation response")
        return response


def position_order(token):
    prefix, seq = token.rsplit(".", 1)
    native = len(prefix.split(".")) == 4
    n = int(seq, 16 if native else 10)
    if not native and n > 2**63 - 1:
        raise ValueError("Pico publication position exceeds store range")
    return prefix, n


def check_native_window(desc):
    stream = desc["stream"]
    native_scope = f"01.{stream['policy']:08x}.{stream['incarnation']}.{stream['stream_epoch']}"
    oldest_scope, oldest = position_order(desc["window"]["oldest_start"])
    head_scope, head = position_order(desc["window"]["head"])
    if oldest_scope != native_scope or head_scope != native_scope or not oldest <= head <= 2**63 - 1:
        raise ValueError("descriptor window differs from native stream")
    return oldest


def check_context(ctx, pi):
    if ctx["executor_id"] != pi:
        raise ValueError("native executor differs from enrolled Pi")
    wspr = ctx["wspr"]
    if wspr["state"] == "known" and ctx["key"]["frame"] > wspr["value"]["frame_count"]:
        raise ValueError("frame index outside accepted plan")


def check_pico_terminal(completion):
    start = completion["start_monotonic_ns"]
    if start is not None and int(start) > int(completion["end_monotonic_ns"]):
        raise ValueError("Pico completion ends before its observed start")
    if completion["mode"] == "wspr":
        frame = completion["frame"]
        correction = frame.get("rf_correction")
        if (correction and correction["source"] == "manual"
                and correction["manual_ppb"] != correction["effective_ppb"]):
            raise ValueError("inconsistent manual RF correction")
        nominal = (frame["dial_hz"] + 1500) * 10**9 + int(frame["placement_nhz"] or 0)
        planned = int(frame["first_planned_utc_ns"]) + (frame["index"] - 1) * 120 * 10**9
        if (
            not 2197265625 < nominal <= 2**63 - 1
            or nominal != int(frame["nominal_center_nhz"])
            or planned != int(completion["planned_start_utc_ns"])
        ):
            raise ValueError("inconsistent Pico frame slot or frequency")


def check_coordinates(points):
    for (cursor, ordinal), (next_cursor, next_ordinal) in pairwise(sorted(points)):
        if (not 0 <= next_ordinal-ordinal <= next_cursor-cursor
                or (next_cursor == cursor) != (next_ordinal == ordinal)):
            raise ValueError("inconsistent publication ordinal")


def window_sample(part, pi, native):
    if native:
        floor = check_native_window(part)
        scope, head = position_order(part["window"]["head"])
        if part["stream"]["executor_id"] != pi:
            raise ValueError("invalid native window binding or bound")
        return scope, (floor,floor), (head,head)
    if part["state"] == "unavailable":
        raise ValueError("receipt store unavailable")
    scope, floor, head = pico_coordinates(part,pi)
    points = [(floor, int(part["floor_ordinal"])), (head, int(part["head_ordinal"]))]
    if "after_ordinal" in part:
        first = int(part["after_ordinal"])
        points.append((position_order(part["after"])[1], first))
        for ordinal, row in enumerate(part.get("records", ()), first + 1):
            points.append((position_order(row["position"])[1], ordinal))
    return scope, *points


def check_progress(previous, current):
    if previous[0] != current[0]:
        raise ValueError("observation window changed scope")
    if current[2][0] < previous[2][0]:
        raise ValueError("observation head regressed")
    if current[1][0] < previous[1][0]:
        raise ValueError("observation floor regressed")
    check_coordinates([*previous[1:], *current[1:]])


def pico_coordinates(part, pi, *points):
    """Check ordering in both coordinate systems, including equality at each endpoint."""
    if part["pi"] != pi:
        raise ValueError("receipt window differs from enrolled Pi")
    scope, head = position_order(part["head"])
    coords = [(0, 0)]
    for token, ordinal in (("origin", "floor_ordinal"), ("head", "head_ordinal"), *points):
        binding, number = position_order(part[token])
        if binding != scope:
            raise ValueError("receipt position differs from window scope")
        coords.append((number, int(part[ordinal])))
    check_coordinates(coords)
    floor = position_order(part["origin"])[1]
    if floor > head:
        raise ValueError("receipt floor exceeds head")
    return scope, floor, head


def native_expiry(doc, pi, submitted):
    floor = check_native_window(doc)
    scope, pos = position_order(submitted)
    floor_scope, _ = position_order(doc["window"]["oldest_start"])
    if (doc["stream"]["executor_id"] != pi or doc["reason"] != "position_expired"
            or scope != floor_scope or doc["after"] != submitted or pos >= floor):
        raise ValueError("unverified native expiry")
    return scope, pos, floor


def pico_expiry(doc, pi, submitted):
    part = doc["pico"]
    scope, floor, _ = pico_coordinates(part, pi, ("after", "after_ordinal"))
    if (part["state"] != "expired" or part["after"] != submitted
            or not position_order(submitted)[1] < floor):
        raise ValueError("unverified receipt expiry")
    return scope, int(part["after_ordinal"]), int(part["floor_ordinal"])


def scope_change(doc, pi, submitted):
    native = doc["kind"] == "resync"
    part = doc if native else doc["pico"]
    if native:
        check_native_window(doc)
        if doc["stream"]["executor_id"] != pi:
            raise ValueError("native reset belongs to another executor")
        floor, head = doc["window"]["oldest_start"], doc["window"]["head"]
    else:
        pico_coordinates(part, pi)
        floor, head = part["origin"], part["head"]
    old = position_order(submitted)[0].split(".")
    scope, _ = position_order(head)
    new = scope.split(".")
    if part["after"] != submitted or old == new or len(old) != len(new):
        raise ValueError("unverified source change")
    reason = "stream_changed"
    if native:
        if old[1] != new[1]:
            reason = "policy_changed"
        elif old[2] != new[2]:
            reason = "boot_changed"
    if part["reason"] != reason:
        raise ValueError("source change reason disagrees with the checkpoint")
    return scope, floor, head


def check_page(doc, pi, after=None):
    native = doc["kind"] == "page"
    part = doc if native else doc["pico"]
    if not native and part["state"] != "ready":
        raise ValueError(f"Pico receipt stream {part['state']}")
    head = doc["window"]["head"] if native else part["head"]
    scope, last = position_order(head)
    next_scope, end = position_order(part["next"])
    if scope != next_scope or end > last:
        raise ValueError("page cursor outside its stream")
    if native:
        if doc["stream"]["executor_id"] != pi:
            raise ValueError("native stream differs from enrolled Pi")
        oldest = check_native_window(doc)
        if end < oldest or doc["more"] != (end < last):
            raise ValueError("inconsistent native replay window")
    else:
        _, oldest, _ = pico_coordinates(part, pi, ("after", "after_ordinal"), ("next", "next_ordinal"))
        requested_position = position_order(part["after"])[1]
        if (after is not None and part["after"] != after or requested_position < oldest or requested_position > end
                or int(part["next_ordinal"]) - int(part["after_ordinal"]) != len(part["records"])):
            raise ValueError("receipt page does not continue the requested position")
    seqs = []
    for r in part["records"]:
        if native:
            ctx = r.get("context") or r.get("terminal", {}).get("context")
            if ctx:
                check_context(ctx, pi)
            seqs.append(int(r["seq"]))
        else:
            origin, seq = position_order(r["position"])
            if origin != scope or r["pi"] != pi:
                raise ValueError("Pico receipt differs from enrolled Pi or stream")
            if r["kind"] == "gap":
                previous = 0
                for low, high in r["gap"]["missing_at_receipt"] or ():
                    if not previous < int(low) <= int(high):
                        raise ValueError("inconsistent Pico missing ranges")
                    previous = int(high)
            if r["kind"] == "completion":
                check_pico_terminal(r["completion"])
            seqs.append(seq)
    if (not seqs and end != last) or (seqs and seqs[0] <= (oldest if native else requested_position)):
        raise ValueError("records outside retained replay window")
    if seqs and (seqs[-1] != end or any((b != a + 1 if native else b <= a) for a, b in pairwise(seqs))):
        raise ValueError("discontinuous record sequence")
    if after is not None:
        origin, first = position_order(after)
        if (
            origin != scope
            or (native and seqs and seqs[0] != first + 1)
            or (not seqs and (end != first or end != last))
        ):
            raise ValueError("page does not continue the requested position")
    return part["next"]


def capture(pi, native_position=None, pico_position=None, exchange=request):
    desc = validate(exchange("describe"), "descriptor")
    if desc["executor_id"] != pi or desc["stream"]["executor_id"] != pi:
        raise ValueError("descriptor differs from enrolled Pi")
    oldest = check_native_window(desc)
    if desc["sources"][-1]["state"] != desc["pico"]["state"]:
        raise ValueError("descriptor disagrees on Pico availability")
    scope, _ = position_order(desc["window"]["head"])
    streams = [("read", native_position or scope+".0000000000000000", desc["window"]["head"])]
    if desc["pico"]["state"] == "available":
        pico = desc["pico"]
        scope = "01." + pico["incarnation"]
        if pico_coordinates(pico, pi)[0] != scope:
            raise ValueError("descriptor window differs from Pico incarnation")
        streams.append(("read_pico", pico_position or scope + ".0", desc["pico"]["head"]))
    else:
        if pico_position is not None:
            raise ValueError("cannot resume unavailable Pico receipt stream")
        print("Pico receipt stream unavailable", file=sys.stderr)
    for op, cursor, target in streams:
        target_scope, stop = position_order(target)
        native = op == "read"
        sample = window_sample(desc if native else desc["pico"],pi,native)
        previous_head = stop
        resume_scope, resume = position_order(cursor)
        if resume_scope == target_scope and not 0 <= resume <= stop:
            raise ValueError("resume position outside the described stream")
        while True:
            doc = validate(exchange(op, cursor), *(("page", "resync") if op == "read" else ("pico_page",)))
            current = window_sample(doc if native else doc["pico"],pi,native)
            check_progress(sample,current)
            sample = current
            if resume_scope != target_scope:
                if not (doc["kind"] == "resync" if op == "read" else doc["pico"]["state"] == "resync"):
                    raise ValueError("expected a verified change of stream")
                scope, cursor, head = scope_change(doc,pi,cursor)
                if scope != target_scope or position_order(head)[1] < previous_head:
                    raise ValueError("source changed during capture")
                resume_scope = scope
                previous_head = position_order(head)[1]
                yield doc
                continue
            if doc["kind"] == "resync":
                native_expiry(doc, pi, cursor)
                if position_order(doc["window"]["head"])[1] < previous_head:
                    raise ValueError("observation head regressed during capture")
                cursor = doc["window"]["oldest_start"]
                previous_head = position_order(doc["window"]["head"])[1]
                yield doc
                continue
            if op == "read_pico" and doc["pico"]["state"] == "expired":
                pico_expiry(doc, pi, cursor)
                if position_order(doc["pico"]["head"])[1] < previous_head:
                    raise ValueError("observation head regressed during capture")
                cursor = doc["pico"]["origin"]
                previous_head = position_order(doc["pico"]["head"])[1]
                yield doc
                continue
            cursor = check_page(doc, pi, cursor)
            scope, n = position_order(cursor)
            if scope != target_scope:
                raise ValueError("stream changed during capture")
            part_head = doc["window"]["head"] if op == "read" else doc["pico"]["head"]
            current_head = position_order(part_head)[1]
            if current_head < previous_head:
                raise ValueError("observation head regressed during capture")
            previous_head = current_head
            yield doc
            if n >= stop:
                break
