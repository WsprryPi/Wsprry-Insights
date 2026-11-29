"""Read the opt-in local WsprryPi major-1 observation socket or its trusted page export."""

import errno
import grp
import json
import math
import os
import pwd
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


def validate(doc, *kinds):
    if not isinstance(doc, dict) or type(doc.get("major")) is not int or doc["major"] != 1:
        raise ValueError("expected a major-1 observation document")
    if doc.get("kind") not in kinds or doc.get("contract") != CONTRACT:
        raise ValueError(f"unexpected observation response {doc.get('kind')!r} ({doc.get('reason', '')})")
    error = next(VALIDATOR.iter_errors(doc), None)
    if error:
        raise ValueError(f"invalid major-1 {doc['kind']} document")
    return doc


def pages(stream):
    while line := stream.readline(MAX_BODY + 2):
        body = line.removesuffix(b"\n")
        if len(body) > MAX_BODY:
            raise ValueError("observation page exceeds the wire limit")
        yield validate(load(body), "page", "pico_page")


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
    if not sys.platform.startswith("linux") or os.geteuid() != pwd.getpwnam("wsprry-history-reader").pw_uid:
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
        response = load(receive(length))
        sock.settimeout(max(0.001, deadline - time.monotonic()))
        if sock.recv(1):
            raise ValueError("trailing bytes after observation response")
        return response


def position_order(token):
    prefix, seq = token.rsplit(".", 1)
    return prefix, int(seq, 16 if len(prefix.split(".")) == 4 else 10)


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
        s = doc["stream"]
        expected = f"01.{s['policy']:08x}.{s['producer_boot']}.{s['stream_epoch']}"
        oldest_scope, oldest = position_order(doc["window"]["oldest_start"])
        if scope != expected or oldest_scope != scope or end < oldest or doc["more"] != (end < last):
            raise ValueError("inconsistent native replay window")
    seqs = []
    for r in part["records"]:
        if native:
            ctx = r.get("context") or r.get("terminal", {}).get("context")
            if ctx and ctx["executor_id"] != pi:
                raise ValueError("native executor differs from enrolled Pi")
            seqs.append(int(r["seq"]))
        else:
            origin, seq = position_order(r["position"])
            if origin != scope or r["pi"] != pi:
                raise ValueError("Pico receipt differs from enrolled Pi or stream")
            if r["kind"] == "completion" and r["completion"]["mode"] == "wspr":
                c = r["completion"]
                f = c["frame"]
                start, finish = c["start_monotonic_ns"], int(c["end_monotonic_ns"])
                nominal = (f["dial_hz"] + 1500) * 10**9 + int(f["placement_nhz"] or 0)
                planned = int(f["first_planned_utc_ns"]) + (f["index"] - 1) * 120 * 10**9
                if (
                    nominal != int(f["nominal_center_nhz"])
                    or planned != int(c["planned_start_utc_ns"])
                    or (start is not None and int(start) > finish)
                ):
                    raise ValueError("inconsistent Pico frame slot, frequency, or monotonic times")
            seqs.append(seq)
    if (not seqs and end != last) or (seqs and seqs[0] <= (oldest if native else 0)):
        raise ValueError("records outside retained replay window")
    if seqs and (seqs[-1] != end or any(b != a + 1 for a, b in pairwise(seqs))):
        raise ValueError("discontinuous record sequence")
    if after is not None:
        origin, first = position_order(after)
        if (
            origin != scope
            or (seqs and seqs[0] != first + 1)
            or (not seqs and (end != first or end != last))
        ):
            raise ValueError("page does not continue the requested position")
    return part["next"]


def capture(pi, native_position=None, pico_position=None, exchange=request):
    desc = validate(exchange("describe"), "descriptor")
    if desc["executor_id"] != pi:
        raise ValueError("descriptor differs from enrolled Pi")
    stream = desc["stream"]
    native_scope = f"01.{stream['policy']:08x}.{stream['producer_boot']}.{stream['stream_epoch']}"
    oldest_scope, oldest = position_order(desc["window"]["oldest_start"])
    head_scope, head = position_order(desc["window"]["head"])
    if oldest_scope != native_scope or head_scope != native_scope or oldest > head:
        raise ValueError("descriptor window differs from native stream")
    streams = [("read", native_position or desc["window"]["oldest_start"], desc["window"]["head"])]
    if desc["pico"]["state"] == "available":
        pico = desc["pico"]
        scope = "01." + pico["incarnation"]
        if pico["origin"] != scope + ".0" or position_order(pico["head"])[0] != scope:
            raise ValueError("descriptor window differs from Pico incarnation")
        streams.append(("read_pico", pico_position or desc["pico"]["origin"], desc["pico"]["head"]))
    else:
        if pico_position is not None:
            raise ValueError("cannot resume unavailable Pico receipt stream")
        print("Pico receipt stream unavailable", file=sys.stderr)
    for op, cursor, target in streams:
        target_scope, stop = position_order(target)
        previous_head = stop
        resume_scope, resume = position_order(cursor)
        if resume_scope != target_scope or not (oldest if op == "read" else 0) <= resume <= stop:
            raise ValueError("resume position outside the described stream")
        while True:
            doc = validate(exchange(op, cursor), "page" if op == "read" else "pico_page")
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
