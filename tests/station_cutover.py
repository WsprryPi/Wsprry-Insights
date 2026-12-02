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
    if action in ("seed", "queue"):
        config,docs=inputs()
        q=spool.Spool(queue,PI,floor=0)
        for lane in handoff.LANES:
            q.save(read(config,docs,lane),1234)
        print(json.dumps(q.batch(1235)))
        q.db.close()
    elif action == 'checkpoints':
        q=spool.Spool(queue,PI,floor=0)
        print(json.dumps({lane:q.checkpoint(lane) for lane in handoff.LANES}))
        q.db.close()
    elif action == 'reject_extended':
        config,docs=inputs()
        lane,event=json.load(sys.stdin)
        page=docs["read"] if lane=="native" else docs["read_pico"]["pico"]
        idx=next(i for i,row in enumerate(page["records"]) if row["kind"]==event["body"]["kind"])
        page["records"][idx]=event["body"]
        for validate in (lambda:read(config,docs,lane),lambda:central.validate_record(PI,event)):
            try:
                validate()
            except ValueError:
                continue
            raise AssertionError("pre-extension validator accepted extended evidence")
    elif action == 'reconcile':
        from test_association import ordinary, SLOT
        from test_collector import raw_spot
        from wsprry_history import association
        ordinary(db,SLOT,[raw_spot(1,"PJ4/AA0NT","")])
        association.reconcile(db,100)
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


def check_rf(old, queue):
    """A pending batch survives upgrading both ends, including a lost acknowledgment."""
    from test_transmission import PI, KEY, SECRET, FENCE
    from wsprry_history import central, handoff, spool, storage

    before = json.loads(peer(old, "seed", queue))
    assert {r["lane"] for r in before["records"] if r["kind"] == "event"} == set(handoff.LANES)
    # Populate existing reception links under the old collector. Keep its queue
    # pending as if the response was lost before the station upgrade.
    from test_transmission import inputs, read
    config, docs = inputs()
    examples = json.loads((Path(os.environ["HISTORY_PI_SOURCE"]) /
        "docs/development/history-observation/correction-examples.json").read_bytes())
    for lane, form in (("native","terminal"),("pico","completion")):
        event = next(r for r in before["records"] if r["lane"]==lane and r["kind"]=="event" and r["body"]["kind"]==form)
        extended = json.loads(json.dumps(event))
        if lane == "native":
            correction = examples["read"][0]["terminal"]["context"]["correction"]
            extended["body"]["terminal"]["context"]["correction"] = correction
        else:
            correction = examples["read_pico"][0]["completion"]["frame"]["rf_correction"]
            extended["body"]["completion"]["frame"]["rf_correction"] = correction
        page = docs["read"] if lane=="native" else docs["read_pico"]["pico"]
        idx = next(i for i,r in enumerate(page["records"]) if r["kind"]==form)
        page["records"][idx] = extended["body"]
        read(config,docs,lane)
        central.validate_record(PI,extended)
        peer(old,"reject_extended",queue,[lane,extended])
    previous_ack = json.loads(peer(old, "accept", queue, before))
    snapshots = [
        "SELECT frame_key,digest,body FROM wsprry_history.frame_evidence ORDER BY frame_key,digest",
        "SELECT frame_id,report,candidate FROM wsprry_history.linked_candidate ORDER BY frame_id,report,candidate",
        "SELECT id,digest FROM wsprry_history.delivery ORDER BY id",
    ]
    peer(old, "reconcile", queue)
    with psycopg.connect(autocommit=True) as db:
        prior = [db.execute(q).fetchall() for q in snapshots]
        assert all(prior)
        storage.initialize(db)
        active = spool.Spool(queue, PI, floor=0)
        checkpoints = {lane:active.checkpoint(lane) for lane in handoff.LANES}
        assert checkpoints == {k:tuple(v) for k,v in json.loads(peer(old,"checkpoints",queue)).items()}
        assert dict(active.db.execute("SELECT id,payload FROM queue")) == {
            r["id"]:handoff.encode(r) for r in before["records"]
        }
        # Also commit pending legacy IDs for the first time at the new collector.
        # Use a second independently created predecessor queue.
        fresh_queue = queue.with_name("pending")
        pending = json.loads(peer(old, "queue", fresh_queue))
        assert {r["id"] for r in pending["records"]}.isdisjoint(r["id"] for r in before["records"])
        for path, batch in ((queue,before),(fresh_queue,pending)):
            station = active if path == queue else spool.Spool(path, PI, floor=0)
            expected = {lane:station.checkpoint(lane) for lane in handoff.LANES}
            assert station.batch(1236) == batch
            ack = central.accept(db,batch,KEY+"."+SECRET,FENCE)
            assert all(r["status"]=="accepted" for r in ack["results"])
            if path == queue:
                assert ack == previous_ack
            station.db.close()
            station = spool.Spool(path, PI, floor=0)
            replay = station.batch(1237)
            assert replay == batch and central.accept(db,replay,KEY+"."+SECRET,FENCE) == ack
            station.acknowledge(replay,ack,1238)
            assert not station.batch(1239)["records"]
            assert expected == {lane:station.checkpoint(lane) for lane in handoff.LANES}
            station.db.close()
        assert [db.execute(q).fetchall() for q in snapshots[:2]] == prior[:2]
        assert set(prior[2]).issubset(db.execute(snapshots[2]).fetchall())
    print("Pre-extension queues drained at candidate admission. Frame keys, digests, bodies and receiver links matched across upgrade and retry.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("previous_insights",type=Path)
    parser.add_argument("--rf",action="store_true",help="verify the immediate pre-RF reader and collector")
    args = parser.parse_args()
    name = "history_cutover_" + uuid4().hex
    with psycopg.connect(os.environ["HISTORY_TEST_ADMIN_DSN"], autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            os.environ["PGDATABASE"] = name
            with tempfile.TemporaryDirectory() as scratch:
                run = check_rf if args.rf else check
                run(args.previous_insights.resolve(),Path(scratch)/"queue")
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
