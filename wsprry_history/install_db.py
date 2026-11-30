"""Owner-side installer preflight and transactional provisioning on the selected database."""

import argparse
import os
import uuid
from pathlib import Path

import psycopg
from psycopg import sql

from . import storage

ROLES = {"ingest": "wsprry-history-ingest", "poll": "wsprry-history-poll", "viewer": "history_viewer"}


def acl(db, role):
    # A grant option, a column grant, and a whole-table grant are distinct authority.
    return set(db.execute("""
        WITH objects(kind,id,col,acl) AS (
          SELECT 'schema',oid,0,nspacl FROM pg_namespace
          UNION ALL SELECT 'relation',oid,0,relacl FROM pg_class
          UNION ALL SELECT 'column',attrelid,attnum,attacl FROM pg_attribute WHERE attacl IS NOT NULL
        )
        SELECT kind,id,col,privilege_type,is_grantable FROM objects,
          LATERAL aclexplode(acl) a WHERE a.grantee=%s::regrole
        """, (role,)).fetchall())


def role_grants(db, assets):
    for prefix, name in ROLES.items():
        # regrole input requires SQL identifier quoting for the hyphenated roles.
        ident = sql.Identifier(name).as_string(db)
        exists = db.execute("SELECT to_regrole(%s)", (ident,)).fetchone()[0]
        if not exists:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(name)))
        unsafe = db.execute("""
          SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR NOT rolcanlogin
            OR rolconfig IS NOT NULL OR EXISTS (SELECT FROM pg_db_role_setting WHERE setrole=r.oid)
            OR EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid OR roleid=r.oid)
            OR EXISTS (SELECT FROM pg_shdepend d WHERE refclassid='pg_authid'::regclass AND refobjid=r.oid
              AND (dbid<>(SELECT oid FROM pg_database WHERE datname=current_database()) OR deptype<>'a'
                   OR classid NOT IN ('pg_class'::regclass,'pg_namespace'::regclass)))
          FROM pg_roles r WHERE rolname=%s
        """, (name,)).fetchone()[0]
        if unsafe:
            raise ValueError(f"conflicting cluster role {name}")
        grants = (assets / f"{prefix}-grants.sql").read_text()
        template = "insights_check_" + uuid.uuid4().hex
        with db.transaction(force_rollback=True):
            db.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(template)))
            db.execute(grants.replace(ident if ident in grants else name, template))
            allowed = acl(db, template)
        if acl(db, ident) - allowed:
            raise ValueError(f"excess grants on {name}")
        db.execute(grants)


def setup(db, args):
    owner, database, local, ver = db.execute("""
        SELECT pg_get_userbyid(datdba)=current_user,datname,inet_server_addr() IS NULL AND system_user='peer:'||current_user,
               current_setting('server_version_num')::int/10000 FROM pg_database WHERE datname=current_database()
    """).fetchone()
    if not owner or local is not True or database != os.environ["PGDATABASE"] or ver != 17:
        raise ValueError("require the selected local PostgreSQL 17 database owner via peer authentication")
    db.execute("SELECT pg_advisory_xact_lock(1465077842, 1)")
    existing = db.execute("SELECT to_regnamespace('wsprry_history') IS NOT NULL").fetchone()[0]
    if existing and not db.execute("""
        SELECT nspowner=current_user::regrole AND to_regclass('wsprry_history.schema_version') IS NOT NULL
        FROM pg_namespace WHERE nspname='wsprry_history'
    """).fetchone()[0]:
        raise ValueError("unrecognized or foreign-owned Insights schema")
    if db.execute("""
        SELECT EXISTS (SELECT FROM pg_namespace n,LATERAL aclexplode(nspacl) a
          WHERE grantee=0 AND privilege_type='CREATE')
        OR EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,
                   LATERAL aclexplode(relacl) a WHERE n.nspname='wsprry_history' AND grantee=0)
        OR EXISTS (SELECT FROM pg_attribute t JOIN pg_class c ON c.oid=t.attrelid
                   JOIN pg_namespace n ON n.oid=c.relnamespace,LATERAL aclexplode(attacl) a
                   WHERE n.nspname='wsprry_history' AND grantee=0)
        OR EXISTS (SELECT FROM pg_database d,LATERAL aclexplode(datacl) a WHERE
                   datname=current_database() AND grantee=0 AND privilege_type='CREATE')
    """).fetchone()[0]:
        raise ValueError("unsafe public privileges in the selected database")
    storage.initialize(db)
    role_grants(db, args.assets)
    if args.action == "prepare":
        print("existing" if existing else "fresh")
        return
    fence = db.execute("SELECT digest FROM wsprry_history.ingestion_fence WHERE singleton").fetchone()
    if args.fresh_digest and not existing:
        db.execute("INSERT INTO wsprry_history.ingestion_fence VALUES (true,%s)",
                   (bytes.fromhex(args.fresh_digest),))
        fence = (bytes.fromhex(args.fresh_digest),)
    print("open" if fence and fence[0].hex() == args.file_digest else "mismatch" if fence else "closed")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("prepare", "apply"))
    cli.add_argument("assets", type=Path)
    cli.add_argument("--file-digest", default="")
    cli.add_argument("--fresh-digest")
    args = cli.parse_args()
    with psycopg.connect(autocommit=True) as db, db.transaction(force_rollback=args.action == "prepare"):
        setup(db, args)


if __name__ == "__main__":
    main()
