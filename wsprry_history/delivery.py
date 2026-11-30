"""Closed HTTPS ingestion endpoint and verified outbound client."""

import http.client
import os
import signal
import ssl
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import central, observation
from . import handoff as wire


def application(env, respond):
    import psycopg

    def result(status, body=b""):
        respond(
            status,
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ],
        )
        return [body]

    if (
        env.get("wsgi.url_scheme") != "https"
        or env.get("PATH_INFO") != "/v1/batches"
        or env.get("QUERY_STRING")
    ):
        return result("404 Not Found")
    if env.get("REQUEST_METHOD") != "POST":
        return result("405 Method Not Allowed")
    auth = env.get("HTTP_AUTHORIZATION", "")
    if not auth.startswith("Bearer ") or not central.BEARER.fullmatch(auth[7:]):
        return result("403 Forbidden")
    if (
        env.get("CONTENT_TYPE") != "application/json"
        or env.get("HTTP_TRANSFER_ENCODING")
        or env.get("HTTP_CONTENT_ENCODING")
    ):
        return result("400 Bad Request")
    try:
        length = int(env.get("CONTENT_LENGTH", ""))
        if not 0 < length <= wire.BATCH_BYTES:
            return result("413 Payload Too Large")
        data = env["wsgi.input"].read(length)
        wire.check(len(data) == length)
        batch = observation.load(data)
        fence = (
            (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "fence").read_text().strip()
        )
        wire.check(wire.HASH.fullmatch(fence))
        with psycopg.connect(
            autocommit=True,
            connect_timeout=3,
            options="-c statement_timeout=8000 -c lock_timeout=3000",
        ) as db:
            response = central.accept(db, batch, auth[7:], fence)
        return result("200 OK", wire.encode(response))
    except central.Unauthorized:
        return result("403 Forbidden")
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return result("400 Bad Request")
    except (OSError, psycopg.Error):
        return result("503 Service Unavailable")


def endpoint(url, ca=None, *, cadata=None):
    parts = urlsplit(url)
    wire.check(
        parts.scheme == "https"
        and parts.hostname
        and parts.username is None
        and parts.password is None
        and not parts.query
        and not parts.fragment
        and parts.path in ("", "/", "/v1/batches")
    )
    context = ssl.create_default_context(cafile=ca, cadata=cadata)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return http.client.HTTPSConnection(
        parts.hostname, parts.port or 443, context=context, timeout=5
    )


def upload(url, ca, bearer, data, *, cadata=None):
    """Run in the dedicated delivery process. Timers also bound DNS and slow trickles."""
    wire.check(central.BEARER.fullmatch(bearer) and 0 < len(data) <= wire.BATCH_BYTES)
    conn = endpoint(url, ca, cadata=cadata)

    def expired(*_):
        raise TimeoutError("delivery deadline")

    old = signal.signal(signal.SIGALRM, expired)
    try:
        started = time.monotonic()
        signal.setitimer(signal.ITIMER_REAL, 5)
        conn.connect()
        signal.setitimer(
            signal.ITIMER_REAL, max(0.001, 15 - (time.monotonic() - started))
        )
        conn.request(
            "POST",
            "/v1/batches",
            data,
            {"Authorization": "Bearer " + bearer, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            from .reception import retry_delay

            return {
                "delay": retry_delay(response.getheader("Retry-After"))
                if response.getheader("Retry-After")
                else 0,
                "status": response.status,
            }
        size = response.getheader("Content-Length")
        wire.check(
            size
            and size.isdecimal()
            and int(size) <= wire.BATCH_BYTES
            and not response.getheader("Transfer-Encoding")
        )
        answer = response.read(int(size) + 1)
        wire.check(len(answer) == int(size))
        return {"ack": observation.load(answer)}
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
        conn.close()
