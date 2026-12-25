"""Read-only planning checks for independent station worker removal."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'remove_station', Path(__file__).resolve().parents[1]/'packaging/install/remove_station.py')
owner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owner)


class Removal(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        base, units = root/'config', root/'units'
        base.mkdir()
        units.mkdir()
        receipt = base/'station-install.json'
        files = {}
        for unit in owner.WORKERS:
            (units/unit).write_bytes(b'managed')
            files[unit] = hashlib.sha256(b'managed').hexdigest()
            folder = units/(unit+'.d')
            folder.mkdir()
            (folder/'00-insights-upgrade.conf').write_bytes(owner.GUARD)
        receipt.write_text(json.dumps(dict(role='station',commit='a'*40,units=files)))
        self.properties = dict(UnitFileState='disabled',ActiveState='inactive',DropInPaths='')
        def prop(name, key):
            return str(units/name) if key=='FragmentPath' else self.properties[key]
        paths = patch.multiple(owner,BASE=base,UNITS=units,RECORD=receipt,LIVE=root/'live',
                               DROP=root/'drop',prop=prop,trusted=lambda *args: None)
        paths.start()
        self.addCleanup(paths.stop)

    def test_preserves_unrelated_files_and_allows_interrupted_retry(self):
        token = owner.BASE/'token'
        token.touch()
        first = owner.plan()
        self.assertNotIn(token,first)
        self.assertEqual(first[-1],owner.RECORD)
        first[0].unlink()
        self.assertEqual(owner.plan(),first[1:])
        self.assertTrue(token.exists())

    def test_refuses_foreign_unit(self):
        (owner.UNITS/owner.WORKERS[0]).write_bytes(b'custom')
        with self.assertRaisesRegex(ValueError,'Changed service'):
            owner.plan()
        self.assertTrue(owner.RECORD.exists())

    def test_worker_or_override_conflict(self):
        for key, value in [('ActiveState','active'),('UnitFileState','masked'),('DropInPaths','/other')]:
            with self.subTest(key=key),patch.dict(self.properties,{key:value}),self.assertRaises(ValueError):
                owner.plan()

    def test_pending_and_shared_host_conflicts(self):
        for marker in ('station-pending.json','station-pending.hold','collector-install.json','forwarding.enabled'):
            path=owner.BASE/marker
            path.touch()
            with self.subTest(marker=marker),self.assertRaises(ValueError):
                owner.plan()
            path.unlink()
        owner.DROP.touch()
        with self.assertRaisesRegex(ValueError,'observation'):
            owner.plan()

    def test_missing_receipt_does_not_claim_services(self):
        owner.RECORD.unlink()
        with self.assertRaisesRegex(ValueError,'ownership'):
            owner.plan()
