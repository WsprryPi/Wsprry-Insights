"""Exercise the forwarding client with loopback TLS and two disposable trust roots."""

import http.server
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from wsprry_history import delivery


@unittest.skipUnless(shutil.which("openssl"), "requires fixture certificate tool")
class Transport(unittest.TestCase):
    def test_issuer_rollover_hostname_expiry_and_redirect(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)

            def openssl(*args, check=True):
                return subprocess.run(
                    ["openssl", *args], cwd=path, check=check, capture_output=True
                )

            (path / "ca.cnf").write_text(
                "[req]\ndistinguished_name=dn\nx509_extensions=ca\n[dn]\n[ca]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n"
            )
            for label in ("old", "new"):
                openssl(
                    "req",
                    "-x509",
                    "-config",
                    "ca.cnf",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-days",
                    "2",
                    "-subj",
                    "/CN=" + label,
                    "-keyout",
                    label + ".key",
                    "-out",
                    label + ".pem",
                )
            openssl(
                "req",
                "-new",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-subj",
                "/CN=localhost",
                "-keyout",
                "leaf.key",
                "-out",
                "leaf.csr",
            )
            (path / "ext").write_text(
                "subjectAltName=DNS:localhost\nauthorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n"
            )
            for label in ("old", "new"):
                openssl(
                    "x509",
                    "-req",
                    "-in",
                    "leaf.csr",
                    "-CA",
                    label + ".pem",
                    "-CAkey",
                    label + ".key",
                    "-CAcreateserial",
                    "-days",
                    "1",
                    "-extfile",
                    "ext",
                    "-out",
                    label + ".crt",
                )
            (path / "both.pem").write_bytes(
                (path / "old.pem").read_bytes() + (path / "new.pem").read_bytes()
            )
            for offset in (-3600, 2 * 86400):
                self.assertNotEqual(
                    openssl(
                        "verify",
                        "-attime",
                        str(int(time.time()) + offset),
                        "-CAfile",
                        "old.pem",
                        "old.crt",
                        check=False,
                    ).returncode,
                    0,
                )
            calls = []

            class Responder(http.server.BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_POST(self):
                    calls.append(self.path)
                    self.rfile.read(int(self.headers["Content-Length"]))
                    self.send_response(307)
                    self.send_header("Location", "/elsewhere")
                    self.send_header("Retry-After", "181")
                    self.end_headers()

            for label, wrong in (("old", "new"), ("new", "old")):
                with http.server.HTTPServer(("127.0.0.1", 0), Responder) as server:
                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    ctx.load_cert_chain(path / (label + ".crt"), path / "leaf.key")
                    server.socket = ctx.wrap_socket(server.socket, server_side=True)
                    t = threading.Thread(target=server.serve_forever, daemon=True)
                    t.start()
                    try:

                        def post(host, ca):
                            return delivery.upload(
                                f"https://{host}:{server.server_port}",
                                path / (ca + ".pem"),
                                "a" * 32 + "." + "b" * 64,
                                b"{}",
                            )

                        for ca in (label, "both"):
                            self.assertEqual(
                                post("localhost", ca), {"status": 307, "delay": 181}
                            )
                        for host, ca in (("127.0.0.1", "both"), ("localhost", wrong)):
                            with self.assertRaises(ssl.SSLCertVerificationError):
                                post(host, ca)
                    finally:
                        server.shutdown()
                        t.join()
            self.assertEqual(calls, ["/v1/batches"] * 4)
