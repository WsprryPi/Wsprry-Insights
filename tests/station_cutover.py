"""Run the actual predecessor and candidate station spools against disposable PostgreSQL."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

import psycopg
from psycopg import sql


def peer(source, operation, queue, batch=None):
    # Selecting both the package and its observations in a new interpreter keeps
    # the two socket validators independent through the drain.
    return subprocess.run(
        [sys.executable, "-B", "-c", LEGACY, operation, str(queue)],
        cwd=source, env={**os.environ, "PYTHONPATH": os.pathsep.join(map(str,(source/"tests",source)))},
        input=json.dumps(batch), capture_output=True, text=True, check=True,
    ).stdout


LEGACY = """
import json,sys,psycopg
from test_transmission import PI,FENCE,KEY,SECRET,inputs,read
from wsprry_history import central,handoff,spool,storage
action,queue=sys.argv[1:]
with psycopg.connect(autocommit=True) as db:
    if action == 'seed':
        storage.initialize(db)
        config,docs=inputs()
        grant=config['assignments'][0]
        db.execute("INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(%s,'fixture','synthetic')",(PI,))
        db.execute("INSERT INTO wsprry_history.ingestion_fence VALUES(true,%s)",(central.secret_digest(FENCE),))
        db.execute("INSERT INTO wsprry_history.station_key(key_id,pi,digest) VALUES(%s,%s,%s)",(KEY,PI,central.secret_digest(SECRET)))
        db.execute("INSERT INTO wsprry_history.pico_grant(pi,pico,assignment,epoch,commissioned) VALUES(%s,%s,%s,%s,'fixture')",
                   (PI,grant['pico'],grant['assignment'],grant['epoch']))
        q=spool.Spool(queue,PI,floor=0)
        for lane in handoff.LANES:
            q.save(read(config,docs,lane),1234)
        print(json.dumps(q.batch(1235)))
        q.db.close()
    else:
        print(json.dumps(central.accept(db,json.load(sys.stdin),KEY+'.'+SECRET,FENCE)))
"""


def check(old, queue):
    from test_transmission import PI, inputs, read
    from wsprry_history import handoff, spool, storage

    before = json.loads(peer(old, "seed", queue))
    now = 1236 + spool.MAX_AGE
    records = {r["id"]: handoff.encode(r) for r in before["records"]}
    assert records and any(r["kind"] == "event" and r["lane"] == "native" for r in before["records"])
    active = spool.Spool(queue, PI, floor=0)
    prior = {lane:active.checkpoint(lane) for lane in handoff.LANES}
    for _ in range(2):
        # No central acknowledgment during the offline period; expire and reader
        # health bookkeeping must leave every original queue byte intact.
        active.expire(now)
        active.unavailable("native",now)
        assert active.draining()
        assert dict(active.db.execute("SELECT id,payload FROM queue")) == records
        assert active.batch(now) == before
        active.db.close()
        active = spool.Spool(queue, PI, floor=0)
    lost_ack = json.loads(peer(old, "accept", queue, before))
    active.db.close()
    active = spool.Spool(queue, PI, floor=0)
    assert active.draining()
    replay = active.batch(now)
    ack = json.loads(peer(old, "accept", queue, replay))
    assert ack == lost_ack and all(r["status"]=="accepted" for r in ack["results"])
    active.acknowledge(replay,ack,now)
    assert not active.draining() and active.batch(now)["records"] == []
    assert {lane:active.checkpoint(lane) for lane in handoff.LANES} == prior
    with psycopg.connect(autocommit=True) as db:
        snapshot = lambda:db.execute("SELECT frame_key FROM wsprry_history.frame_evidence ORDER BY frame_key").fetchall()
        keys = snapshot()
        assert keys
        storage.initialize(db)
        assert snapshot() == keys
    config, docs = inputs()
    page = read(config, docs, "native", *prior["native"])
    assert page["reason"] == "reset"
    active.save(page,now+1)
    bounds = [r for r in active.batch(now+1)["records"] if r["kind"] == "boundary"]
    assert len(bounds) == 1 and bounds[0]["body"] == {"reason":"reset","previous":prior["native"][0]}
    active.db.close()
    print(f"Verified {len(records)} original delivery IDs, exact bytes, accepted digests, and {len(keys)} frame evidence rows through offline drain and restart.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("previous_insights",type=Path)
    args = parser.parse_args()
    name = "history_cutover_" + uuid4().hex
    with psycopg.connect(os.environ["HISTORY_TEST_ADMIN_DSN"], autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            os.environ["PGDATABASE"] = name
            with tempfile.TemporaryDirectory() as scratch:
                check(args.previous_insights.resolve(),Path(scratch)/"queue")
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
