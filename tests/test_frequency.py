"""Synthetic 20/40 m evidence through the same raw, matcher and analytical paths as the CLI."""

import copy
import os
import time
import unittest
from decimal import Decimal as D
from unittest.mock import patch

import test_collector as collector
import test_reception as provider
from test_association import one_page

from wsprry_history import association, frequency, frequency_report, reception, storage

EXECUTOR = "pico." + "1" * 32
DEVICES = ("A", "B", "C")
CENTERS = {14: 14097100, 7: 7040100}


def arrange(db, end):
    start = end - 11 * 720 - 480
    expires = end + 20000
    db.execute(
        "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(%s,'fixture','simulated')",
        (collector.PI,),
    )
    db.execute(
        """INSERT INTO wsprry_history.pico_grant(pico,assignment,pi,epoch,commissioned)
        VALUES(%s,%s,%s,1,'software fixture')""",
        ("1" * 32, "3" * 32, collector.PI),
    )
    db.execute(
        """INSERT INTO wsprry_history.frequency_epoch VALUES
        ('fit',%s,%s,%s,'pico-gpio','fixture-direct','fixture-X','crystal','fixed-manual',50,true,%s,%s,'synthetic preparation')""",
        (EXECUTOR, "b" * 32, "3" * 32, start, expires),
    )
    db.execute(
        """INSERT INTO wsprry_history.frequency_method VALUES
      ('pico-gpio','fixture-direct','pico-direct-divisor-v1','A','B','C',0.10,1,2000,%s,%s,'analytical fixture only')""",
        (start, expires),
    )
    db.execute(
        "INSERT INTO wsprry_history.frequency_confirmation VALUES(%s,'fit',%s,%s,'fixture baseline readback')",
        (EXECUTOR, end, expires),
    )
    db.execute(
        "INSERT INTO wsprry_history.decoder_frequency VALUES('wd','fixture',%s,%s,'tone-zero',0.01,'synthetic nearest-step decoder')",
        (start, expires),
    )
    for band in CENTERS:
        db.execute(
            "INSERT INTO wsprry_history.call_period VALUES('AA0NT','AA0NT',%s,%s,%s)",
            (band, start, expires // 120 * 120),
        )
        for device in DEVICES:
            db.execute(
                "INSERT INTO wsprry_history.receiver_period VALUES(%s,'RX',%s,%s,%s,%s,'fixture physical chain')",
                ("W1" + device, device, band, start, expires // 120 * 120),
            )
    for device in DEVICES[:2]:
        db.execute(
            "INSERT INTO wsprry_history.receiver_reference VALUES(%s,%s,%s,%s,'verified','locked',0.05,'fixture active chain')",
            (device, "ref-" + device, start, expires),
        )
    seed_frames(db, start, "fit", 0, D("0.75"))
    return start, end


def seed_frames(db, start, epoch, sequence, ppm):
    _, page = collector.examples()
    template = next(
        r
        for r in page["pico"]["records"]
        if (r.get("completion", {}).get("frame") or {}).get("type") == 1
    )
    for i in range(12):
        for j, (band, center) in enumerate(CENTERS.items()):
            slot = start + i * 720 + j * 120
            n = sequence + 2 * i + j + 1
            row = copy.deepcopy(template)
            row.update(
                position=row["position"].rsplit(".", 1)[0] + "." + str(n),
                sequence=str(n),
            )
            ns = str((slot + 1) * 10**9)
            row["completion"].update(
                occurrence=str(n),
                planned_start_utc_ns=ns,
                job="e" * 16 + format(int(ns), "016x"),
            )
            row["completion"]["frame"].update(
                first_planned_utc_ns=ns,
                dial_hz=center - 1500,
                nominal_center_nhz=str(center * 10**9),
                placement_nhz="0",
            )
            storage.ingest(db, collector.PI, [one_page(page, row)])
            db.execute(
                """INSERT INTO wsprry_history.frequency_binding SELECT frame_key,digest,%s,%s,0.1,0.05,'simulated frozen synthesizer'
                          FROM wsprry_history.frame_evidence WHERE slot=%s""",
                (epoch, slot + 1, slot),
            )
            for k, device in enumerate(DEVICES):
                # Approx 0.75 ppm, retained even when outside D's ordinary screen.
                delta = ppm * D(center) / 1000000 + (D("0.02") * k)
                freq = (D(center) - frequency.TONE_ZERO + delta).quantize(D("0.01"))
                raw = provider.raw(
                    n * 10 + k,
                    True,
                    slot=slot,
                    band=band,
                    tx_sign="AA0NT",
                    tx_loc="EM18",
                    rx_sign="W1" + device,
                    receiver="RX",
                    hz=str(round(freq)),
                    mhz=format(freq / 1000000, "f"),
                )
                parsed = reception.parse(
                    "wd",
                    raw,
                    slot,
                    band,
                    {"calls": ["AA0NT"], "receivers": [["W1" + device, "RX"]]},
                )
                reception.retain(db, "wd", [parsed], None)
    association.reconcile(db, 100)


@unittest.skipUnless(
    os.getenv("HISTORY_TEST_ADMIN_DSN"), "requires disposable PostgreSQL"
)
class Frequency(unittest.TestCase):
    setUp = collector.PostgreSQL.setUp

    def test_end_to_end(self):
        end = int(time.time()) // 120 * 120
        first, last = arrange(self.db, end)
        result = frequency_report.report(self.db, EXECUTOR, first, last, publish=True)
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["bands"]["14"]["common_frames"], 12)
        self.assertEqual(result["suggestion"]["delta_ppb"], 751)
        self.assertEqual(len(result["points"]), 72)
        self.assertTrue(frequency_report.review(self.db, result["id"])["reproducible"])
        self.assertEqual(
            self.db.execute(
                "SELECT validity FROM wsprry_history.frequency_advisory"
            ).fetchone(),
            ("current",),
        )
        for sql, args in (
            (
                "INSERT INTO wsprry_history.receiver_reference VALUES('A','new-chain',%s,%s,'verified','locked',0.05,'overlaps mid-frame')",
                (first + 50, first + 65),
            ),
            (
                "UPDATE wsprry_history.pico_grant SET closed=now(),retired_evidence='rotation',incarnation=repeat('e',32),last_position=1,drain_until=now()",
                (),
            ),
            ("UPDATE wsprry_history.match_epoch SET generation=generation+1", ()),
            (
                "DELETE FROM wsprry_history.frequency_binding WHERE frame_key=(SELECT min(frame_key) FROM wsprry_history.frequency_binding)",
                (),
            ),
        ):
            with self.subTest(sql=sql), self.db.transaction(force_rollback=True):
                self.db.execute(sql, args)
                self.assertIsNone(
                    self.db.execute(
                        "SELECT suggestion FROM wsprry_history.frequency_advisory"
                    ).fetchone()[0]
                )
                if "mid-frame" in sql:
                    revised = frequency_report.inputs(self.db, EXECUTOR, first, last)
                    self.assertEqual(max(len(r["refs"] or []) for r in revised), 2)
        with self.db.transaction(force_rollback=True):
            self.db.execute(
                "UPDATE wsprry_history.frequency_run SET expires_at=now()-interval '1 second'"
            )
            self.assertEqual(
                self.db.execute(
                    "SELECT validity,suggestion FROM wsprry_history.frequency_advisory"
                ).fetchone(),
                ("stale", None),
            )
        self.db.execute(
            "UPDATE wsprry_history.frequency_confirmation SET valid_until=valid_until-1"
        )
        self.assertEqual(
            self.db.execute(
                "SELECT validity,suggestion FROM wsprry_history.frequency_advisory"
            ).fetchone(),
            ("evidence changed", None),
        )
        replay = frequency_report.review(self.db, result["id"])
        self.assertTrue(replay["reproducible"])
        self.assertIsNone(replay["suggestion"])
        self.db.execute("UPDATE wsprry_history.frequency_run SET package=NULL")
        self.assertFalse(frequency_report.review(self.db, result["id"])["reproducible"])
        self.assertEqual(
            self.db.execute(
                "SELECT validity,suggestion FROM wsprry_history.frequency_advisory"
            ).fetchone(),
            ("evidence expired", None),
        )

    def test_independent_evaluation_and_late_parent_revision(self):
        now = int(time.time()) // 120 * 120
        past = now - 14400
        first, until = arrange(self.db, past)
        with patch.object(frequency_report, "generation_time", return_value=past):
            fit = frequency_report.report(self.db, EXECUTOR, first, until, publish=True)
        self.assertIsNotNone(fit["suggestion"])
        self.db.execute(
            "UPDATE wsprry_history.frequency_epoch SET until_slot=%s WHERE epoch='fit'",
            (past,),
        )
        self.db.execute(
            """INSERT INTO wsprry_history.frequency_epoch SELECT 'post',executor_key,boot,assignment,backend,
            profile,oscillator,reference_mode,correction_mode,%s,stationary,%s,%s,'independent applied fixture'
            FROM wsprry_history.frequency_epoch WHERE epoch='fit'""",
            (fit["suggestion"]["result_ppb"], past, now + 3000),
        )
        self.db.execute(
            "UPDATE wsprry_history.frequency_confirmation SET epoch='post',confirmed_at=%s,valid_until=%s",
            (now, now + 1800),
        )
        after = first + 14400
        seed_frames(self.db, after, "post", 100, D(0))
        result = frequency_report.report(
            self.db, EXECUTOR, after, now, previous_id=fit["id"], publish=True
        )
        self.assertEqual(result["reasons"], [])
        self.assertIsNone(result["suggestion"])
        self.assertLess(abs(D(result["evaluation"]["observed_hz"])), D("0.05"))
        self.assertEqual(
            self.db.execute(
                "SELECT validity FROM wsprry_history.frequency_advisory WHERE id=%s",
                (result["id"],),
            ).fetchone(),
            ("current",),
        )
        self.db.execute(
            "UPDATE wsprry_history.match_window SET dirty=true WHERE slot=%s", (first,)
        )
        self.assertEqual(
            self.db.execute(
                "SELECT validity FROM wsprry_history.frequency_advisory WHERE id=%s",
                (result["id"],),
            ).fetchone(),
            ("fitting evidence changed or expired",),
        )
        with self.assertRaisesRegex(ValueError, "fitting evidence changed"):
            frequency_report.report(
                self.db, EXECUTOR, after, now, previous_id=fit["id"]
            )

    def test_adversarial_matrix(self):
        end = int(time.time()) // 120 * 120
        first, last = arrange(self.db, end)
        rows = frequency_report.inputs(self.db, EXECUTOR, first, last)
        confirm = {"epoch": "fit", "confirmed_at": end, "valid_until": end + 30000}

        def run(rs=None, now=end, **kwargs):
            return frequency.analyze(rows if rs is None else rs, confirm, now, **kwargs)

        def changed(modifier):
            rs = copy.deepcopy(rows)
            for r in rs:
                modifier(r)
            return rs

        def set_offset(r, hz):
            center = r["nominal_nhz"] / frequency.NHZ
            r["report"]["frequency_mhz"] = str(
                (center - frequency.TONE_ZERO + hz) / frequency.PPM
            )

        def offsets(primary):
            return changed(
                lambda r: set_offset(r, primary * D(CENTERS[r["band"]]) / CENTERS[14])
            )

        def primary_width(rs, path):
            for r in rs:
                r["method"]["path_bound_hz"] = str(path)
                r["refs"] and r["refs"][0].update(uncertainty_hz=0)
                r["binding"]["realization_bound_hz"] = 0
                r["conventions"][0]["quantum_hz"] = 1
                if r["band"] == 7:
                    r["conventions"][0]["quantum_hz"] = D("0.01")

        def withheld(rs, phrase):
            decision = run(rs)
            self.assertIsNone(decision["suggestion"])
            self.assertIn(phrase, " ".join(decision["reasons"]))

        ok = run()
        self.assertEqual(ok["reasons"], [])
        self.assertTrue(
            any(p["inside"] is False and not p["rejected"] for p in ok["points"])
        )
        self.assertEqual(ok["frames"][0]["receivers"], 3)
        self.assertEqual(len(ok["trends"]), 2)

        def ordinary(r):
            r["report"].update(source="live", hz=CENTERS[r["band"]] + 3)
            r.update(receivers=None, refs=None)
            r["conventions"][0].update(basis="center", quantum_hz=1)

        public = run(changed(ordinary))
        self.assertEqual(public["frames"][0]["hz"], 3)
        self.assertTrue(all(p["quantum"] == 1 for p in public["points"]))
        self.assertIsNone(public["suggestion"])
        synth = changed(lambda r: r["binding"].update(realized_tones_nhz=[1, 2, 3, 4]))
        withheld(synth, "realization disagrees")
        si = changed(
            lambda r: (
                r["epoch_info"].update(backend="pico-si5351"),
                r["method"].update(
                    backend="pico-si5351", mapping="pico-si5351-divisor-v1"
                ),
            )
        )
        self.assertEqual(
            run(si)["suggestion"]["setting"], "si5351.manual_correction_ppb"
        )

        def observed_span(r, short):
            index = (r["cycle"] - first) // 720
            band_offset = (r["cycle"] - first) % 720
            slot = (
                first
                + index * 600
                + (index * 5 // 11) * 120
                + band_offset
                - (120 if short and index == 11 else 0)
            )
            r["cycle"] = slot
            r["binding"].update(observed_start=slot + 1, utc_error_s=0)

        exact = run(changed(lambda r: observed_span(r, False)))
        self.assertEqual(exact["reasons"], [])
        withheld(changed(lambda r: observed_span(r, True)), "below two hours")

        def reference_difference(r, difference):
            offset = {"A": -difference / 2, "B": difference / 2, "C": D(0)}[
                r["receivers"][0]["device"]
            ]
            set_offset(r, D(CENTERS[r["band"]]) / 1000000 + offset)
            r["binding"]["realization_bound_hz"] = 0
            if r["refs"]:
                r["refs"][0]["uncertainty_hz"] = "0.395"

        agreed = run(changed(lambda r: reference_difference(r, D(1))))
        self.assertEqual(agreed["reasons"], [])
        self.assertEqual(agreed["bands"]["14"]["u_hz"], 1)
        withheld(
            changed(lambda r: reference_difference(r, D("1.001"))),
            "reference estimates disagree",
        )
        moved = changed(
            lambda r: (
                r["report"].update(receiver_locator="FN20")
                if r["cycle"] >= first + 4000 and r["report"]["receiver"] == "W1A"
                else None
            )
        )
        move_result = run(moved)
        self.assertEqual(len(move_result["trends"]), 4)
        self.assertIsNone(move_result["suggestion"])
        disputed_epoch = run(changed(lambda r: r.update(epoch_conflict=True)))
        self.assertFalse(disputed_epoch["trends"])
        self.assertEqual(len(disputed_epoch["frames"]), 24)
        for shift in (D(-8), D(8)):
            result = run(offsets(shift))
            self.assertEqual(result["bands"]["14"]["hz"], shift)
            self.assertEqual(result["suggestion"]["delta_ppb"] > 0, shift > 0)
            self.assertLess(
                abs(result["suggestion"]["predicted_residual_hz"]), D("0.01")
            )

        for shift, u, eligible in [
            (D(2), D("0.99"), True),
            (D(2), D(1), False),
            (D("2.1"), D(1), True),
            (D("1.99"), D("0.75"), False),
            (D(4), D("1.01"), False),
        ]:
            with self.subTest(offset=shift, u=u):
                rs = offsets(shift)
                primary_width(rs, u - D("0.5"))
                self.assertEqual(run(rs)["suggestion"] is not None, eligible)
        for field, value, reason in [
            ("backend", "pi-rp1", "unsupported backend"),
            ("backend", "pi-legacy", "unsupported backend"),
            ("reference_mode", "external", "unsupported backend"),
            ("correction_mode", "gps", "unsupported backend"),
            ("stationary", False, "unsupported backend"),
        ]:
            with self.subTest(field=field, value=value):
                withheld(
                    changed(
                        lambda r, field=field, value=value: r["epoch_info"].update(
                            {field: value}
                        )
                    ),
                    reason,
                )
        withheld(
            changed(lambda r: r["method"].update(mapping="reverse-sign")), "mapping"
        )
        withheld(changed(lambda r: r["method"].update(step_ppb=10000)), "rounded")
        withheld(changed(lambda r: r.update(binding=None)), "binding")
        withheld(changed(lambda r: r.update(placement_nhz=None)), "frequency chain")
        withheld(changed(lambda r: r["wspr_frame"].update(count=2)), "Type 1")
        withheld(changed(lambda r: r.update(conventions=[])), "rejected evidence")
        withheld(
            changed(lambda r: r["refs"] and r["refs"][0].update(reference_id="shared")),
            "share a frequency",
        )
        withheld(
            changed(lambda r: r["refs"] and r["refs"][0].update(lock_state="unlocked")),
            "holdover",
        )
        withheld(
            changed(
                lambda r: r["refs"] and r["refs"][0].update(valid_until=r["cycle"] + 30)
            ),
            "holdover",
        )
        withheld(
            changed(lambda r: r["method"].update(path_bound_hz="1.1")),
            "allowance exceeds",
        )
        withheld(
            changed(
                lambda r: r["report"].update(independent_key=None, reason="ambiguous")
            ),
            "rejected evidence",
        )
        withheld(
            changed(lambda r: r["binding"].update(observed_start=end + 20)),
            "execution time",
        )
        withheld([r for r in rows if r["cycle"] > first + 120], "fewer than 12")
        withheld(
            [
                r
                for r in rows
                if r["report"]["receiver"] != "W1C" or r["cycle"] < first + 4000
            ],
            "corroborator lacks",
        )
        withheld(
            changed(
                lambda r: (
                    set_offset(r, D(20)) if r["report"]["receiver"] == "W1C" else None
                )
            ),
            "corroborator conflict",
        )
        withheld(
            changed(
                lambda r: (
                    set_offset(r, D(15)) if r["report"]["receiver"] == "W1A" else None
                )
            ),
            "reference estimates disagree",
        )
        withheld(
            changed(
                lambda r: set_offset(r, D(18)) if r["cycle"] >= first + 4200 else None
            ),
            "changing",
        )
        withheld(
            changed(lambda r: set_offset(r, D(-6)) if r["band"] == 7 else None), "40 m"
        )
        self.assertIsNone(run(now=end + 3601)["suggestion"])
        self.assertIsNone(run(superseded=True)["suggestion"])
        recent = ok["bands"]["14"]["latest"]
        # The earlier of the two bands is the limiting latest observation.
        age_limit = recent + 1800
        confirm["confirmed_at"] = int(age_limit)
        self.assertNotIn(
            "reference frames stale", " ".join(run(now=age_limit)["reasons"])
        )
        self.assertIn(
            "reference frames stale",
            " ".join(run(now=age_limit + D("0.01"))["reasons"]),
        )
        confirm["confirmed_at"] = end
        clones = rows + [copy.deepcopy(rows[0]) for _ in range(15)]
        noisy = run(clones)
        self.assertEqual(noisy["frames"][0]["hz"], ok["frames"][0]["hz"])
        self.assertIsNone(noisy["suggestion"])
        # Lose one device midway. Trend lines split, and a drifting population cannot manufacture stability.
        sparse = [
            r
            for r in rows
            if r["cycle"] < first + 4200 or r["report"]["receiver"] != "W1A"
        ]
        self.assertGreater(len(run(sparse)["trends"]), 2)
        withheld(sparse, "fewer than 12")

        previous = dict(ok, generated=end, until_slot=end)
        later = offsets(D(0))
        shift = 14400
        for r in later:
            r["frame_id"] += "post"
            r["cycle"] += shift
            r["binding"]["observed_start"] += shift
            r["epoch_info"].update(
                epoch="post",
                first_slot=end,
                until_slot=end + 30000,
                manual_ppb=ok["suggestion"]["result_ppb"],
            )
        confirm.update(
            epoch="post", confirmed_at=end + shift, valid_until=end + shift + 1800
        )
        post = run(later, now=end + shift, previous=previous)
        self.assertEqual(post["reasons"], [])
        self.assertEqual(post["evaluation"]["observed_hz"], 0)
        self.assertIsNone(post["suggestion"])
        bad = dict(previous, until_slot=end + shift)
        self.assertIsNone(run(later, now=end + shift, previous=bad)["evaluation"])
