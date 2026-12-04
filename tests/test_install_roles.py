"""Exercise the packaged PostgreSQL grants on the same paths as the installed workers."""

import os
import unittest
from pathlib import Path

import psycopg
from psycopg import sql

import test_collector as collector
from test_reception import SLOT, page, raw
from wsprry_history import association, install_db, reception, wd10
from test_wd10 import spot, response

ASSETS = Path(__file__).resolve().parents[1] / "packaging/systemd"


@unittest.skipUnless(os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL")
class InstalledRoles(unittest.TestCase):
    def setUp(self):
        admin = psycopg.connect(os.environ["HISTORY_TEST_ADMIN_DSN"], autocommit=True)
        self.addCleanup(admin.close)
        for role in install_db.ROLES.values():
            if not admin.execute("SELECT FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                self.addCleanup(admin.execute, sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        collector.PostgreSQL.setUp(self)

    def test_retrieval_reconciliation_viewers_and_role_reuse(self):
        db = self.db
        for _ in range(2):
            with db.transaction():
                install_db.role_grants(db, ASSETS)
        db.execute("INSERT INTO wsprry_history.call_period VALUES ('K1ABC','K1ABC',3,%s,%s)", (SLOT,SLOT+120))
        db.execute('SET ROLE "wsprry-history-poll"')
        reception.plan(db, SLOT, SLOT+120, "backfill")
        self.assertTrue(reception.work(db, "live", "backfill", lambda *a: page([raw(1)])))
        self.assertEqual(db.execute("SELECT state,row_count FROM wsprry_history.rx_scan WHERE source='live'").fetchone(),
                         ("complete",1))
        wd10.plan(db,"K1ABC",SLOT,SLOT+120)
        row=dict(spot(0), tx_sign="K1ABC",band=80,insights_slot=SLOT)
        self.assertTrue(wd10.work(db,"K1ABC",lambda *_:response([row])))
        self.assertEqual(db.execute("SELECT state,row_count FROM wsprry_history.wd10_slot").fetchone(),("complete",1))
        self.assertGreater(association.reconcile(db), 0)
        db.execute("RESET ROLE")
        for role in install_db.ROLES.values():
            db.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
            for statement in ("UPDATE wsprry_history.station SET enabled=true", "DELETE FROM wsprry_history.station_key",
                              "CREATE TABLE wsprry_history.unauthorized(n int)"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    db.execute(statement)
            if role == "history_viewer":
                for view in ("wd10_decodes","wd10_coverage","reception_detail","transmission_timeline","linked_report","frequency_advisory"):
                    db.execute(sql.SQL("SELECT * FROM wsprry_history.{} LIMIT 1").format(sql.Identifier(view)))
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    db.execute("SELECT * FROM wsprry_history.station_key")
            db.execute("RESET ROLE")
        db.execute("GRANT UPDATE ON wsprry_history.station TO history_viewer")
        with self.assertRaisesRegex(ValueError, "excess grants"), db.transaction():
            install_db.role_grants(db, ASSETS)
