"""Destination transaction and provenance regressions on disposable local files."""
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from wsprry_history import destination as dest, spool
from wsprry_history import station


class Destination(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.pi = "1" * 32
        self.old = "https://a.example"
        self.new = "https://b.example:8443"
        self.token = "a" * 32 + "." + "b" * 64
        self.other = "c" * 32 + "." + "d" * 64
        self.creds = self.root / "credentials"
        self.creds.mkdir(mode=0o700)
        (self.root / "station-delivery.lock").touch()
        (self.creds / "token").write_text(self.token)
        (self.root / "reader.json").write_text(json.dumps(dict(pi=self.pi, assignments=[])))
        (self.root / "forwarder.json").write_text(json.dumps(dict(pi=self.pi, endpoint=self.old, ca=None)))
        self.stack.enter_context(patch.object(station, "CONFIG", self.root))
        self.stack.enter_context(patch.object(station, "config", lambda name: json.loads((self.root / name).read_bytes())))
        # Packaged systemd tests cover file ownership. This fixture runs as an ordinary user.
        self.stack.enter_context(patch.object(dest.install_status, "safe", lambda *a, **k: None))

    def read(self):
        with dest.connection() as db:
            return dest.preview(db)

    def move(self, target, key):
        _, revision = self.read()
        args = self.pi, revision, target, key * 32
        self.assertTrue(dest.request(*args))
        return args

    def test_origin(self):
        self.assertEqual(dest.origin("HTTPS://[2001:0db8::1]:443/"), "https://[2001:db8::1]")
        self.assertEqual(dest.origin("https://A.Example:443"), self.old)
        self.assertEqual(dest.origin(self.old + "/v1/batches", legacy=True), self.old)
        for url in ("http://host", "https://x@y", "https://host:0", "https://host:99999", "https://x?",
                    "https://a#", "https://x/%2f", "https://bad[::1]", "https://[::1]oops", "https://x:"):
            with self.subTest(url=url), self.assertRaises(dest.DestinationError):
                dest.origin(url)

    def test_retry_and_supersession(self):
        args = self.move(self.new, "1")
        self.assertFalse(dest.request(*args))
        state, revision = self.read()
        self.assertEqual((state["active"],state["pending"]), (self.old,self.new))
        with self.assertRaisesRegex(dest.DestinationError, "request_id_conflict"):
            dest.request(*args[:2], self.old, args[3])
        with self.assertRaisesRegex(dest.DestinationError, "stale_revision"):
            dest.request(*args[:3], "2"*32)
        self.move(self.old, "3")
        self.assertFalse(dest.request(*args))
        newer, rev = self.read()
        self.assertEqual((newer["active"],newer["pending"]), (self.old,None))
        self.assertNotEqual(rev,revision)
        with self.assertRaisesRegex(dest.DestinationError, "stale_revision"):
            dest.check_preview(newer, rev, self.pi, args[1])

    def test_first_enrollment_identity_and_atomicity(self):
        (self.root / "forwarder.json").unlink()
        (self.creds / "token").unlink()
        _, revision = self.read()
        with self.assertRaisesRegex(dest.DestinationError, "identity_mismatch"):
            dest.request("9"*32, revision, self.new, "1"*32)
        self.assertFalse(dest.database().exists())
        with patch.object(os, "replace", side_effect=OSError("interrupt")), self.assertRaises(OSError):
            dest.request(self.pi, revision, self.new, "1"*32)
        self.assertFalse(dest.database().exists())
        self.move(self.new, "1")
        self.assertEqual(dest.bundle(self.read()[0])["origin"], None)
        (self.root / "reader.json").unlink()
        with self.assertRaisesRegex(dest.DestinationError, "identity_changed"):
            self.read()

    def test_provision_requires_binding_and_explicit_trust(self):
        self.move(self.new,"1")
        _, revision = self.read()
        with patch.object(dest.delivery,"endpoint") as endpoint:
            endpoint.return_value.connect.side_effect = OSError("TLS")
            with self.assertRaises(OSError):
                dest.provision("receive", self.pi, revision, self.new, self.other)
            self.assertEqual(self.read()[1], revision)
            endpoint.return_value.connect.side_effect = None
            with self.assertRaisesRegex(dest.DestinationError, "credential_origin_conflict"):
                dest.provision("receive", self.pi, revision, self.new, self.token)
            dest.provision("receive", self.pi, revision, self.new, self.other)
            state, new_revision = self.read()
            self.assertEqual((state["active"],state["pending"]), (self.new,None))
            self.assertEqual(dest.bundle(state)["token"],self.other)
            with self.assertRaisesRegex(dest.DestinationError, "stale_revision"):
                dest.provision("rollback", self.pi, revision, self.new)
            with self.assertRaisesRegex(dest.DestinationError, "no_rollback"):
                dest.provision("rollback", self.pi, new_revision, self.new)
        self.move(self.old,"2")
        self.assertEqual(dest.bundle(self.read()[0])["token"],self.token)

    def test_unbound_legacy_secret_cannot_move(self):
        (self.root / "forwarder.json").unlink()
        self.move(self.new, "1")
        _, rev = self.read()
        with patch.object(dest.delivery, "endpoint"), self.assertRaisesRegex(dest.DestinationError, "credential_origin_conflict"):
            dest.provision("receive", self.pi, rev, self.new, self.token)
        self.assertEqual(self.read()[1], rev)

    def test_after_profile_stage_before_publish(self):
        self.move(self.new, "1")
        _, rev = self.read()
        with patch.object(dest.delivery,"endpoint"), patch.object(dest,"save_route",side_effect=OSError), self.assertRaises(OSError):
            dest.provision("receive",self.pi,rev,self.new,self.other)
        state, current = self.read()
        self.assertEqual((current,state["pending"]), (rev,self.new))
        self.assertNotIn("token",dest.bundle(state))
        with dest.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM profiles").fetchone()[0],1)

    def test_orphaned_upload_retains_delivery_barrier(self):
        from wsprry_history import handoff

        batch = {"records": [{"sample": 1}]}
        queue = self.stack.enter_context(patch("wsprry_history.station.Spool")).return_value
        queue.batch.return_value = batch
        done = subprocess.CompletedProcess([], 0, stdout=handoff.encode({"ack": {}}))
        with dest.barrier() as fd, patch.object(subprocess, "run", return_value=done) as run:
            station.send_batch(queue, {"origin": self.old, "revision": None}, 8, fd)
            inherited = run.call_args.kwargs["pass_fds"]
            child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.buffer.read()"],
                                     pass_fds=inherited, stdin=subprocess.PIPE)
        try:
            with (self.root / "station-delivery.lock").open("rb") as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            child.communicate(timeout=5)
        with dest.barrier(True):
            pass

    def test_scoped_ack_and_backoff(self):
        queue=spool.Spool(self.root/"queue.sqlite",self.pi)
        with closing(queue.db):
            with queue.db:
                queue.put("native","health",None,None,{},123)
            batch=queue.batch(124)
            response=dict(v=1,batch=dest.handoff.digest(batch),results=[
                dict(id=r["id"],digest=dest.handoff.digest(r),status="accepted") for r in batch["records"]])
            queue.defer(900,403)
            queue.select_destination("new")
            self.assertIsNone(queue.remote_backoff())
            queue.acknowledge(batch,response,130,self.new,"new")
            self.assertEqual(queue.status()["queued"],0)
            self.assertEqual(queue.db.execute("SELECT origin FROM delivery_origin").fetchone()[0],self.new)
