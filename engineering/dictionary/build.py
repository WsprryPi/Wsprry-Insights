"""Build a standalone dictionary from disposable, empty databases."""

import json
import os
import re
import sqlite3
import subprocess
from collections import Counter
from contextlib import closing
from pathlib import Path

import psycopg

from wsprry_history import destination, spool, storage

HERE = Path(__file__).resolve().parent
SOURCE = Path(storage.__file__).parent

# These paths require human review when the corresponding application logic changes.
STEPS = [
    ("completed", "match_run", "Matcher"),
    ("match_input_report", "match_run", "Matcher"),
    ("frequency_input", "frequency_run", "Estimator"),
    ("frame_evidence", "frame_witness", "Trigger"),
    ("match_run", "match_window", "Worker update"),
    ("queue", "delivery", "Forwarding"),
]


def collector(objects, links):
    with psycopg.connect(os.environ["DICTIONARY_TEST_DSN"]) as db, db.transaction(force_rollback=True):
        if db.execute("SELECT to_regnamespace('wsprry_history')").fetchone()[0]:
            raise ValueError("Use an empty disposable database")
        storage.initialize(db)
        version = db.execute("SELECT max(version) FROM wsprry_history.schema_version").fetchone()[0]
        sources = {p.name: p.read_text() for p in SOURCE.glob("*.sql")}
        for name, kind, cols, keys, parents, deps in db.execute((HERE / "catalog.sql").read_text()):
            pattern = rf"(?:CREATE (?:OR REPLACE )?(?:TABLE|VIEW) (?:IF NOT EXISTS )?|ALTER TABLE )wsprry_history\.{re.escape(name)}\b"
            files = sorted(f for f, sql in sources.items() if re.search(pattern, sql, re.I))
            if name == "schema_version":
                files.append("storage.py")
            if not files:
                raise ValueError(f"Missing source for {name}")
            objects[name] = dict(kind=kind, cols=cols, keys=keys, src=" + ".join(files),
                                 store="PostgreSQL · wsprry_history")
            links.extend((parent, name, "Foreign key") for parent in parents)
            links.extend((dep, name, "View input") for dep in deps)
        return version, db.info.server_version // 10000


def station(objects, db, filename, source):
    for name, sql in db.execute("""SELECT name, sql FROM sqlite_schema
            WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"""):
        if name in objects:
            raise ValueError(f"Duplicate object name {name}")
        cols = [
            [field, typ, bool(required or (pk and typ == "INTEGER")), default]
            for _, field, typ, required, default, pk in db.execute("SELECT * FROM pragma_table_info(?)", (name,))
        ]
        objects[name] = dict(kind="s", cols=cols, keys=[sql], src=source, store="SQLite · " + filename)


def build():
    objects, links = {}, list(STEPS)
    version, postgres = collector(objects, links)
    with closing(spool.Spool(":memory:", "0" * 32).db) as queue:
        station(objects, queue, "queue.sqlite", "spool.py")
    with closing(sqlite3.connect(":memory:")) as routes:
        for statement in destination.TABLES:
            routes.execute(statement)
        station(objects, routes, "station-destinations.sqlite", "destination.py")

    template = (HERE / "template.html").read_text()
    for parent, child, _ in links:
        if parent not in objects or child not in objects:
            raise ValueError(f"Unknown relationship endpoint {parent} → {child}")
    cards = re.findall(r'data-name="(\w+)"', template)
    if len(cards) != 16:
        raise ValueError("Review the four rows of the overview")
    paths = [(i, i + 1) for i in range(15) if i % 4 != 3]
    paths += [(1, 7), (7, 8), (11, 12), (9, 3), (3, 12)]
    for i, j in paths:
        if not any(a == cards[i] and b == cards[j] for a, b, _ in links):
            raise ValueError(f"Review overview arrow {cards[i]} → {cards[j]}")
    counts = Counter(item["kind"] for item in objects.values())
    revision = os.environ.get("GITHUB_SHA") or subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    tokens = {
        "@REVISION": revision, "@SHORT": revision[:8], "@VERSION": str(version),
        "@POSTGRES": str(postgres), "@TABLES": str(counts["r"]), "@VIEWS": str(counts["v"]),
        "@STATION": str(counts["s"]),
        "DICTIONARY_DATA": json.dumps([objects, links]).replace("<", "\\u003c"),
    }
    for token, value in tokens.items():
        if token not in template:
            raise ValueError(f"Missing template token {token}")
        template = template.replace(token, value)
    output = Path("build/pages/dictionary.html")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template)
    for name in ("index.html", "reporting.html"):
        output.with_name(name).write_text((HERE / name).read_text())
    print(output, revision, version, counts, sum(len(d["cols"]) for d in objects.values()), "columns")


if __name__ == "__main__":
    build()
