"""Reject noisy hosts and invalid controls before interpreting measurements."""

from copy import deepcopy
from itertools import permutations
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aggregate_replay
import replay_burst
from integrated import DATA
from long_sync import read_cbor
from qualification import check_plans, LAYOUTS, LIB
from qualification_host import check_coverage, cpulist, GIB, verify
from qualification_replay import (
    CLOCK,
    ROUNDS,
    check_clocks,
    hook_diagnostics,
    order,
    retained_log,
)
from readiness_report import process
from replay_mainnet import FINAL
from memory_samples import fields, progress
from replay_memory import (
    BASE,
    TUNED,
    SECOND,
    changes,
    compare_followup,
    paired_summary,
    process_summary,
    verify_heap,
)


class Activation(unittest.TestCase):
    def setUp(self):
        self.folder = DATA.parent / "qualification/activation-stock"
        self.record = read_cbor(self.folder, "network")

    def test_real_upstream_headers(self):
        import v2_activation as a
        import activation_vectors

        result = a.report(self.folder)
        self.assertEqual(result, a.read(self.folder / "summary.json"))
        self.assertFalse(result["signed"])
        epochs = result["positive"]["epochs"]
        self.assertEqual([e["version"] for e in epochs], [[12, 0]] * 4)
        self.assertEqual([e["fields"] for e in epochs], [10] * 4)
        self.assertEqual([e["era"] for e in epochs], list(a.ERAS))
        samples = list(a.vectors(self.folder, result))
        self.assertEqual(len(samples), 7)
        self.assertEqual(samples[4]["block"], self.record["chain"][epochs[1]["height"]-1].hex())
        self.assertEqual(samples[5]["block"], self.record["chain"][result["positive"]["paymentHeight"]].hex())
        self.assertEqual(samples[6]["block"], self.record["chain"][result["positive"]["successorHeight"]].hex())
        activation_vectors.check(result, samples)
        for index, key, value in ((1, "stake", [1, 2]), (2, "case", "first3"),
                                  (4, "block", samples[0]["block"]), (5, "block", samples[1]["block"]),
                                  (6, "block", samples[2]["block"])):
            wrong = deepcopy(samples)
            wrong[index][key] = value
            with self.assertRaises(ValueError):
                activation_vectors.check(result, wrong)
        # A single header version spans the boundary. Requesting signed
        # activation must not allow a ten-field Conway block.
        with self.assertRaisesRegex(ValueError, "wrong signed header layout"):
            a.check_valid(self.record, True)

    def test_header_and_body_changes_across_eras(self):
        import v2_activation as a

        chain = self.record["chain"]
        for e, tip in enumerate(self.record["tips"]):
            raw = chain[tip["block"]]
            for invalid in (raw[:1] + b"\x05" + raw[2:], raw + b"\x00", raw[:-1]):
                with self.assertRaises(ValueError):
                    a.decode(invalid, e, False)
            with self.assertRaises(ValueError):
                a.decode(raw, e, True)
            with self.assertRaises(ValueError):
                a.decode(raw, (e+1) % 4, False)

    def test_issuer_signatures_cover_each_era(self):
        import v2_activation as a

        for epoch, tip in enumerate(self.record["tips"]):
            raw = self.record["chain"][tip["block"]]
            header, signature = a.cbor2.loads(raw)[1][0]
            encoded = a.cbor2.dumps([header, signature])
            body = raw[3 + len(encoded):]
            bad = bytes([signature[0] ^ 1]) + signature[1:]
            with self.assertRaisesRegex(ValueError, "KES leaf"):
                a.decode(raw[:3] + a.cbor2.dumps([header, bad]) + body, epoch, False)
            header[8][1] += 1
            with self.assertRaisesRegex(ValueError, "OCert signature"):
                a.decode(raw[:3] + a.cbor2.dumps([header, signature]) + body, epoch, False)

    def test_wrong_transition_restore_or_promotion(self):
        import v2_activation as a

        for key in ("restored", "received", "tips", "payment", "views", "finalView"):
            data = deepcopy(self.record)
            if key == "restored":
                data[key]["tip"] = "ReplayStart (origin)"
            elif key == "received":
                data[key].pop()
            elif key == "tips":
                data[key][1]["era"] = "Babbage"
            elif key == "payment":
                data[key] = "0"*64
            elif key == "views":
                data[key][2] = data[key][1]
            else:
                data[key] = data["views"][2]
            with self.subTest(key=key), self.assertRaises(ValueError):
                a.check_valid(data, False)


class CombinedEvidence(unittest.TestCase):
    def test_build_and_observation_mixing(self):
        import v2_candidate as v

        record = json.loads((DATA.parent / "qualification/combined.json").read_bytes())
        self.assertEqual(v.check(record), record["manifest"]["tools"]["build"]["candidate"])
        for path, changed in [
            (("activation", "tools", "binary"), "0" * 64),
            (("vectors", 1, "stake"), [1, 2]),
            (("vectors", 6, "block"), record["vectors"][5]["block"]),
            (("controls", 0, "firstInvalid", "parent"), "0" * 64),
            (("controls", 1, "plan"), "0" * 64),
            (("partition", "rollbackBlocks"), 0),
            (("fullSize", "outage", "after"), 0),
            (("manifest", "tools", "inputs", "codec"), "0" * 64),
            (("failedSteps",), ["Run the full-size producer and relay with the same build"]),
        ]:
            broken = deepcopy(record)
            parent = broken
            for part in path[:-1]:
                parent = parent[part]
            parent[path[-1]] = changed
            with self.subTest(path=path), self.assertRaises(ValueError):
                v.check(broken)

    def test_archive_bytes_before_extraction(self):
        import v2_candidate as v
        from zipfile import ZipFile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / "archives"
            downloads.mkdir()
            path = downloads / "candidate.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("summary.json", b"{}")
            meta = [dict(name="trial", size_in_bytes=path.stat().st_size,
                         digest="sha256:" + v.digest(path))]
            v.unpack(meta, downloads, root / "ok")
            self.assertEqual((root / "ok/trial/summary.json").read_bytes(), b"{}")
            path.write_bytes(path.read_bytes() + b"!")
            with self.assertRaisesRegex(ValueError, "changed archive"):
                v.unpack(meta, downloads, root / "failed")
            self.assertFalse((root / "failed").exists())


class RelayWorkload(unittest.TestCase):
    def test_full_size_fork_and_all_controls_share_the_candidate(self):
        from hashlib import sha256
        import v2_partition as v

        folder = DATA.parent / "qualification"
        outage = v.read(folder / "full-size-pair.json")
        controls = v.read(folder / "delayed-controls.json")
        fork = v.read(folder / "full-size-fork.json")
        identity = outage["manifest"]["tools"]
        for result in (outage, controls, fork):
            manifest = result["manifest"]
            self.assertEqual(sha256((json.dumps(manifest, indent=2)+"\n").encode()).hexdigest(),
                             result["pin"])
            self.assertEqual(manifest["tools"]["build"]["candidate"], identity["build"]["candidate"])
            self.assertEqual(manifest["tools"]["cli"], identity["cli"])
            self.assertEqual(manifest["source"], outage["manifest"]["source"])
        trial = fork["partition"]
        self.assertEqual(fork["conclusion"], "success")
        self.assertEqual({k: trial[k] for k in ("binary", "plan")}, identity["build"]["candidate"])
        self.assertIs(trial["signedCommitments"], True)
        for field in ("cli", "pools", "outputs", "traffic", "demandRows", "transactions",
                      "scripts", "scriptBlake2b256"):
            self.assertEqual(trial[field], outage["fullSize"][field])
        self.assertEqual((trial["securityParam"], trial["slotMs"]), (v.K, v.SLOT_MS))
        self.assertEqual(trial["discardedBlocks"], trial["discard"]["block"]+1)
        self.assertEqual(trial["discardedBlocks"] - trial["commonBlocks"], trial["rollbackBlocks"])
        self.assertTrue(0 < trial["rollbackBlocks"] <= v.K)
        self.assertEqual(trial["discard"]["slot"] // v.EPOCH, 2)
        self.assertLess(trial["discard"]["block"], trial["switched"]["block"])
        self.assertLess(trial["opened"]["block"], trial["blocks"])
        self.assertGreaterEqual(trial["peerEnd"]["block"]+1, trial["blocks"])
        self.assertEqual(trial["roots"][:2], trial["discardedRoots"][:2])
        self.assertNotEqual(trial["roots"][2], trial["discardedRoots"][2])
        for field in ("blocks", "transactions", "scripts"):
            self.assertEqual(sum(row[field] for row in trial["perEpoch"]), trial[field])
        for i, (_, proof) in enumerate(zip(trial["perEpoch"], trial["boundaryProofs"], strict=True)):
            self.assertEqual(proof["roots"], trial["roots"][i:i+2])
            self.assertEqual(proof["valid"], trial["pools"]*2)
            self.assertEqual(proof["rejected"], proof["valid"]*7)

    def test_delayed_receipts_use_same_validator_and_stop_at_parent(self):
        from hashlib import sha256
        folder = DATA.parent / "qualification"
        pair = json.loads((folder / "full-size-pair.json").read_text())["fullSize"]
        trial = json.loads((folder / "delayed-controls.json").read_text())
        manifest = trial["manifest"]
        self.assertEqual(sha256((json.dumps(manifest, indent=2)+"\n").encode()).hexdigest(),
                         trial["pin"])
        self.assertEqual([r["control"] for r in trial["controls"]], ["missing", "incorrect"])
        for result in trial["controls"]:
            self.assertEqual({k:result[k] for k in ("binary", "plan")},
                             manifest["tools"]["build"]["candidate"])
            for key in ("binary", "plan", "cli", "outputs", "pools", "traffic", "transactions",
                        "scripts", "epochLength", "slotMs"):
                self.assertEqual(result[key], pair[key])
            bad = result["firstInvalid"]
            self.assertEqual(bad["height"], result["validatedBlocks"])
            self.assertEqual(bad["height"], result["relayTip"]["block"] + 1)
            self.assertEqual(bad["parent"], result["relayTip"]["hash"])
            self.assertEqual(bad["slot"] // result["epochLength"], 2)
            self.assertGreater(bad["transactions"], 0)
            self.assertNotEqual(bad["expected"], bad["supplied"])
            self.assertEqual(bad["supplied"] is None, result["control"] == "missing")
            self.assertEqual(result["rejectionReason"], "InvalidCommitment")
            self.assertEqual(len(result["slowSubmissions"]), 1)

    def test_full_size_partition_archive(self):
        import v2_partition as v

        folder = DATA.parent / "qualification/stock-partition"
        data = read_cbor(folder, "network")
        report = v.audit(data, False)
        self.assertEqual(report | dict(archive=v.digest(folder / "network.cbor.gz")),
                         v.read(folder / "summary.json"))
        self.assertEqual(report["outputs"], v.MAINNET_OUTPUTS)
        self.assertFalse(report["signedCommitments"])
        selected = data["chain"][data["opened"]["block"]+1:report["blocks"]]
        self.assertEqual(sum(len(v.decode_block(raw, missing=True)[2]) for raw in selected), 479)
        with self.assertRaises(ValueError):
            v.audit(data, False, **v.PILOT)

    def test_reduced_partition_archive(self):
        import v2_pair as pair
        import v2_partition as v

        folder = DATA.parent / "qualification/partition-pilot"
        data, archive = pair.load_trial(folder, False, None, None, v.PILOT["outputs"])
        summary = v.audit(data, False, **v.PILOT)
        self.assertEqual(summary | dict(archive=archive), v.read(folder / "summary.json"))
        self.assertFalse(summary["signedCommitments"])
        self.assertEqual(summary["commonBlocks"] + summary["rollbackBlocks"],
                         summary["discardedBlocks"])
        with self.assertRaises(ValueError):
            v.audit(data, False)
        rows = v.select(data["discarded"], data["discard"], False)
        roots = list(map(bytes.fromhex, summary["roots"]))
        for change in (dict(losingView=data["recoveredView"]), dict(shortIds=[]),
                       dict(shortRejection="")):
            with self.assertRaises(ValueError):
                v.discarded_branch(data | change, rows, summary["commonBlocks"], roots, False)

    def test_disconnected_producer_lost_ledger_view(self):
        from fractions import Fraction
        import gzip
        import math

        with gzip.open(DATA.parent / "qualification/forecast-stop.json.gz") as stream:
            run = json.load(stream)
        network = run["network"]
        events = [e["data"] for e in run["events"]]
        slots = {kind: [e["slot"] for e in events if e["kind"] == kind] for kind in (
            "TraceStartLeadershipCheck", "TraceNodeNotLeader", "TraceAdoptedBlock", "TraceNoLedgerView")}
        starts = slots.pop("TraceStartLeadershipCheck")
        self.assertEqual(sorted(n for rows in slots.values() for n in rows), starts)
        self.assertEqual(starts[-1], network["epochLength"]-1)
        horizon = math.ceil(3 * network["securityParam"] / Fraction(str(network["activeSlotsCoeff"])))
        last = slots["TraceAdoptedBlock"][-1]
        missing = slots["TraceNoLedgerView"]
        self.assertEqual(missing, [n for n in starts if n > last + horizon])
        self.assertEqual((last, horizon, missing[0], len(missing)), (10795, 2122, 12918, 1075))

    def test_only_retry_explicit_slow_rejection_once(self):
        from unittest.mock import Mock
        import v2_capacity as v
        from workload import Payment

        result = json.loads((DATA.parent / "qualification/delayed-timeout.json").read_text())
        response = result["submissionError"]
        reason = response[1][0][1][0][1]
        payment = Payment(b"test", bytes.fromhex(reason.split('"')[1]))
        conn = Mock()
        record = {}
        conn.exchange.return_value = response
        with patch("builtins.print"):
            v.submit_demand(conn, payment, record)
        conn.submit.assert_called_once_with(payment.tx)
        self.assertEqual(record["slowSubmissions"], [dict(tx=payment.txid.hex(), reason=reason)])
        for reply in ([1], [2], [2, [[6, [[7, "OtherError"]]]]],
                      [2, [[6, [[7, reason.replace(payment.txid.hex(), "0"*64)]]]]]):
            conn = Mock()
            conn.exchange.return_value = reply
            if reply == [1]:
                v.submit_demand(conn, payment, record)
            else:
                with self.assertRaises(ValueError):
                    v.submit_demand(conn, payment, record)
            conn.submit.assert_not_called()
        conn.exchange.return_value = response
        conn.submit.side_effect = ValueError("second rejection")
        with patch("builtins.print"), self.assertRaisesRegex(ValueError, "second rejection"):
            v.submit_demand(conn, payment, {})
        conn.submit.assert_called_once_with(payment.tx)

    def test_partition_closes_both_live_connections(self):
        from contextlib import ExitStack
        from links import link
        import socket

        with ExitStack() as stack:
            listener = stack.enter_context(socket.socket())
            listener.settimeout(3)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with link(listener.getsockname()[1], 10, 0.1) as (port, stats):
                client = stack.enter_context(socket.create_connection(("127.0.0.1", port), 3))
                peer = stack.enter_context(listener.accept()[0])
                peer.settimeout(3)
                client.sendall(b"a")
                self.assertEqual(peer.recv(1), b"a")
                peer.sendall(b"b")
                self.assertEqual(client.recv(1), b"b")
            self.assertEqual(stats["bytes"], 2)
            self.assertEqual(peer.recv(1), b"")
            self.assertEqual(client.recv(1), b"")

    def test_partition_needs_a_real_fork_and_selected_tip(self):
        import v2_partition as v

        chain = read_cbor(DATA / "v2", "network")["chain"]
        body, key, _ = v.decode_block(chain[-1])
        tip = dict(block=body[0], slot=body[1], hash=key.hex())
        rows = v.select(chain, tip, True)
        self.assertEqual(v.point(rows, tip), len(chain)-1)
        self.assertEqual(v.intersection(chain, chain[:3] + [b"other"]), 3)
        for invalid in (chain, chain[:5], [b"other"], chain+[b"extra"]):
            with self.assertRaises(ValueError):
                v.intersection(chain, invalid)
        with self.assertRaises(ValueError):
            v.intersection([0]+[1]*(v.K+2), [0]+[2]*(v.K+1))
        for invalid in (tip | dict(hash="0"*64), tip | dict(slot=tip["slot"]+1),
                        tip | dict(block=-1)):
            with self.assertRaises(ValueError):
                v.point(rows, invalid)
        with self.assertRaises(ValueError):
            v.select(chain[:4]+chain[5:], tip, True)

    def test_full_size_stock_chain(self):
        import v2_pair as pair

        folder = DATA.parent / "qualification/stock-pair"
        live = read_cbor(folder, "network")
        summary = pair.audit_chain(live, signed=False, heap=pair.HEAP, lead=pair.LEAD)
        summary.update(pair.check_peer(live, summary["perEpoch"]),
                       archive=pair.digest(folder / "network.cbor.gz"), plan=None)
        self.assertEqual(summary, pair.read(folder / "summary.json"))
        self.assertEqual(summary["binary"], pair.NODE_SHA256)
        self.assertFalse(summary["signedCommitments"])
        with self.assertRaises(ValueError):
            pair.report(folder, signed=True)

    def test_full_size_candidate_receipt(self):
        from hashlib import sha256
        import v2_pair as pair

        result = pair.read(DATA.parent / "qualification/full-size-pair.json")
        manifest = result["manifest"]
        for name, digest in (("manifest", result["pin"]), ("fork", manifest["fork"]),
                             ("relays", manifest["relays"])):
            encoded = (json.dumps(result[name], indent=2) + "\n").encode()
            self.assertEqual(sha256(encoded).hexdigest(), digest)
        trial = result["fullSize"]
        self.assertIs(trial["signedCommitments"], True)
        self.assertEqual({k: trial[k] for k in ("binary", "plan")},
                         manifest["tools"]["build"]["candidate"])
        self.assertEqual(trial["cli"], manifest["tools"]["cli"])
        self.assertEqual(trial["outputs"], pair.MAINNET_OUTPUTS)
        rows = trial["perEpoch"]
        for field in ("blocks", "transactions", "scripts"):
            self.assertEqual(sum(row[field] for row in rows), trial[field])
        self.assertEqual(len(trial["roots"]), len(rows) + 1)
        for e, (_, proof) in enumerate(zip(rows, trial["boundaryProofs"], strict=True)):
            self.assertEqual(proof["roots"], trial["roots"][e:e+2])
            self.assertEqual(proof["valid"], 2 * trial["pools"])
            self.assertEqual(proof["rejected"], 7 * proof["valid"])

    def test_full_size_relay_evidence(self):
        import v2_pair as pair

        blocks = list(range(1033))
        epochs = [dict(blocks=300), dict(blocks=330), dict(blocks=403)]
        outage = dict(before=95, stopped=98, offline=301, opened=692, after=1033)
        live = dict(chain=blocks, received=blocks, outage=outage, relayProbes={"utxo": 1},
                    probes={"utxo": 1}, peakKiB=500, relayPeakKiB=[100, 200],
                    link=dict(targetRttMs=90.84, bytes=1024))
        self.assertEqual(pair.check_peer(live, epochs)["outage"], outage)
        for change in (dict(received=blocks[:-1]), dict(received=blocks[::-1]),
                       dict(relayProbes={}), dict(peakKiB=0), dict(relayPeakKiB=[100]),
                       dict(outage=outage | dict(offline=299)),
                       dict(outage=outage | dict(stopped=300)),
                       dict(outage=outage | dict(after=1031)),
                       dict(link=dict(targetRttMs=90.84, bytes=0))):
            with self.assertRaises(ValueError):
                pair.check_peer(live | change, epochs)

    def test_delayed_controls_require_the_first_nonempty_block(self):
        """Synthetic headers test the archive reader only. No KES signatures are produced."""
        import cbor2
        from election_trial import decode_block
        import independent_v2 as other
        import v2_pair as pair

        folder = DATA.parent / "qualification/stock-pair"
        stock = read_cbor(folder, "network")
        roots = list(map(bytes.fromhex, pair.read(folder / "summary.json")["roots"]))
        for fault in ("missing", "incorrect"):
            live = dict(stock, control=fault, controlBinary="a"*64, binary="b"*64,
                        chain=[], relayPeakKiB=[100], validated=[])
            del live["received"]
            previous = None
            for raw in stock["chain"]:
                body, _, ids = decode_block(raw, missing=True)
                body[2] = previous
                height, slot = body[:2]
                epoch = slot // (20 * pair.K)
                active, future = roots[epoch:epoch+2]
                tx = other.transactions(ids)[0]
                expected = other.commitment(pair.MAGIC, slot, epoch, tx,
                                            other.elections(epoch, active, future))
                bad = epoch == 2 and bool(ids)
                if not bad:
                    body.append(expected)
                elif fault == "incorrect":
                    state = other.elections(epoch, active, other.digest(future))
                    body.append(other.commitment(pair.MAGIC, slot, epoch, tx, state))
                header = cbor2.dumps([body, bytes(448)])
                key = other.digest(header)
                if bad and "received" not in live:
                    supplied = "Nothing" if fault == "missing" else body[10].hex()
                    live.update(received=live["chain"].copy(), invalidHash=key.hex(),
                                error=f"InvalidCommitment {expected.hex()} {supplied}")
                if "received" not in live:
                    live["validated"].append(key.hex())
                    live["relayTip"] = dict(block=height, slot=slot, hash=key.hex())
                live["chain"].append(raw[:3] + header + raw[-body[6]:])
                previous = key
            args = dict(signed=True, heap=pair.HEAP, lead=pair.LEAD)
            result = pair.audit_chain(live, fault=fault, **args)
            self.assertFalse(result["signedCommitments"])
            self.assertEqual(pair.check_control(live, result)["validatedBlocks"],
                             len(live["received"]))
            for change in (dict(received=live["received"][:-1]),
                           dict(validated=live["validated"] + [live["invalidHash"]]),
                           dict(invalidHash="0"*64), dict(error="InvalidCommitment"),
                           dict(relayTip=live["relayTip"] | dict(hash=live["invalidHash"]))):
                with self.assertRaises(ValueError):
                    pair.check_control(live | change, result)

    def test_upstream_capacity_archive(self):
        import v2_capacity as v
        from hashlib import sha256

        folder = DATA.parent / "qualification/upstream-capacity"
        record = read_cbor(folder, "capacity")
        archive = sha256((folder / "capacity.cbor.gz").read_bytes()).hexdigest()
        self.assertEqual(v.audit(record) | dict(archiveSha256=archive), v.read(folder / "summary.json"))
        with self.assertRaises(ValueError):
            v.audit_chain(record, signed=True, lead=v.LEAD, heap=v.HEAP)
        for change in (dict(probes={}), dict(binary="0"*64), dict(traffic="1"*64),
                       dict(chain=record["chain"][1:]), dict(batches=record["batches"][:-1])):
            with self.assertRaises(ValueError):
                v.audit(record | change)

    def test_signed_rejection_records(self):
        import re
        import election_trial as v

        archive = read_cbor(v.ROOT / "results/readiness/v2", "network")
        for name in ("missing", "incorrect"):
            case = archive[name]
            roots = re.findall(r'"([a-f0-9]{64})"', case["error"])
            if name == "missing":
                roots.append("missing")
            case["reapplication"] = [" ".join([s, "InvalidCommitment", *roots])
                                     for s in ("initial", "restored")]
            v.check_network(archive)
            for bad in ([], case["reapplication"][::-1], case["reapplication"][:1],
                        [line.replace(roots[0], "0"*64) for line in case["reapplication"]]):
                with patch.dict(case, reapplication=bad), self.assertRaisesRegex(ValueError, "reapplication"):
                    v.check_network(archive)
            case["inputs"] = {"config.json": b'{"ShelleyGenesisFile":"../outside"}', "../outside": b""}
            with self.assertRaisesRegex(ValueError, "replay inputs"):
                v.replay_negative(case, Path("unused"))

    def test_transfer_requires_distinct_forecast_and_signed_promotion(self):
        import v2_suite as v

        archived = dict(transfer=dict.fromkeys(v.PRIVATE_FILES, b"x"), chain=[])
        network = dict(transitions=[dict(root="a"), dict(root="b")])
        initial = dict(current="a", forecast="a")
        changed = dict(current="a", forecast="b", activeStake=10, forecastStake=10+v.PAYMENT)
        results = dict(epochs=[initial, changed])
        with patch.object(v, "recheck_private", return_value=results):
            self.assertEqual(v.transfer(archived, network, "analyser"), results)
            for delta in (dict(forecast="a"), dict(forecast="c"), dict(forecastStake=11),
                          dict(current="b")):
                with patch.dict(changed, delta), self.assertRaises(ValueError):
                    v.transfer(archived, network, "analyser")
            with patch.dict(archived, transfer={}), self.assertRaises(ValueError):
                v.transfer(archived, network, "analyser")

    def test_suite_digest_and_tool_mixing(self):
        from hashlib import sha256
        import v2_suite as v

        path = Path("suite")
        tools = dict(build=dict(candidate=dict(binary="1"*64, plan="2"*64), analyser="4"*64), cli="3"*64)
        relay = dict(candidate=tools["build"]["candidate"], cli=tools["cli"])
        trial = {name: dict(inputs={}, reapplication=["initial", "restored"])
                 for name in ("missing", "incorrect")}
        with patch.object(v, "digest", return_value=v.PIN), \
                patch.object(v, "read_cbor", return_value=trial), \
                patch.object(v, "check_network", return_value=({}, {})), \
                patch.object(v, "transfer", return_value={}), \
                patch.object(v, "signed", return_value={}), \
                patch.object(v, "fork_record", return_value=tools), \
                patch.object(v, "relay_record", return_value=relay):
            report = v.evidence(path, tools)
            with patch.dict(trial, missing={}), self.assertRaisesRegex(ValueError, "missing rejection"):
                v.evidence(path, tools)
            with patch.object(v, "replay_negative", return_value=[]), self.assertRaisesRegex(ValueError, "changed rejection"):
                v.evidence(path, tools, path)
            raw = json.dumps(report).encode()
            pin = sha256(raw).hexdigest()
            with patch.object(Path, "read_bytes", return_value=raw):
                self.assertEqual(v.verify(path, pin), report)
                with self.assertRaises(ValueError):
                    v.verify(path, "0"*64)
                with patch.dict(relay, cli="9"*64), self.assertRaises(ValueError):
                    v.verify(path, pin)
                with patch.object(v, "signed", return_value={"extra": True}), self.assertRaises(ValueError):
                    v.verify(path, pin)
                with patch.object(v, "tools", return_value={}), self.assertRaises(ValueError):
                    v.verify(path, pin, (path, path, path))

    def test_relay_record_and_faults(self):
        import cbor2
        import v2_network as v
        from pair_input import h

        # Structural fixture only. The live nodes are responsible for signature
        # and ledger validation. Keep one zero-stake pool in all three views.
        pool, idle = bytes(28).hex(), (b"x"*28).hex()
        keys = {pool: {"vrf": bytes(32).hex()}, idle: {"vrf": (b"v"*32).hex()}}

        def snap(a, b):
            funds = dict(stakeSet=a, stakeMark=b)
            return dict(total=funds, pools={pool: funds, idle: dict(stakeSet=0, stakeMark=0)})

        end = 55 + v.PAYMENT
        snapshots = {0: snap(55, 55), 1: snap(55, end), 2: snap(end, end)}
        roots = v.linked_roots(snapshots, keys)
        parent, chain, txs = None, [], []
        for i, count in enumerate((13, 5, 11)):
            indices = range(len(txs), len(txs) + count)
            bodies = [{0: j} for j in indices]
            witnesses = [{5: {}} if j % 4 == 1 else {} for j in indices]
            fields = [bodies, witnesses, {}, []]
            terms = list(map(cbor2.dumps, fields))
            ids = [h(cbor2.dumps(b)) for b in bodies]
            txs.extend(ids)
            state = v.consensus(i, *roots[i:i+2])
            signed = v.combine(v.MAGIC, i, i, v.trie(ids), state)
            header = [i, i, parent, None, None, None, sum(map(len, terms)),
                      h(b"".join(map(h, terms))), None, None, signed]
            raw = [header, bytes(448)]
            parent = h(cbor2.dumps(raw))
            chain.append(cbor2.dumps([7, [raw, *fields]]))
        markers = dict.fromkeys(v.probes(100, [55, 0]), 2_000_000)
        links = dict(relay=dict(bytes=10, targetRttMs=90.84),
                     edge=dict(bytes=20, targetRttMs=209.39))
        record = dict(snapshots=snapshots, registrations=keys, outputs=100,
                      probes=dict.fromkeys(v.ROLES, markers), length=1, chain=chain,
                      relays=dict.fromkeys(v.ROLES[1:], snapshots[2]), traffic=v.digest(v.TRAFFIC),
                      batches=[txs[:13], txs[13:18], [], txs[18:20], txs[20:]],
                      rejection="PlutusV2 evaluation failed",
                      candidate=dict(binary="a"*64, plan="b"*64), cli="c"*64,
                      genesisHash="d"*64, slotMs=1,
                      outage=dict(before=0, stopped=0, offline=1, after=2), links=links)
        with patch.object(v, "read", return_value=[55, 0]):
            summary = v.check(record)
            self.assertEqual(summary["scriptsByEpoch"], [3, 2, 2])
            self.assertEqual(summary["transactionsByEpoch"], [13, 5, 11])
            self.assertEqual(summary["scripts"], 7)
            self.assertEqual(summary["proofs"], dict(pool=12, rejectedPool=84,
                                                     transaction=29, rejectedTransaction=145))
            gap = record["outage"]
            for change in (dict(chain=chain[:-1]), dict(batches=record["batches"][::-1]),
                           dict(outage=gap | dict(stopped=1, offline=2)),
                           dict(outage=gap | dict(offline=0)),
                           dict(outage=gap | dict(after=1)),
                           dict(snapshots={**snapshots, 1: snap(55, 55)}),
                           dict(relays=dict.fromkeys(v.ROLES[1:], snapshots[0])),
                           dict(registrations={pool: keys[pool]}),
                           dict(rejection="unrelated failure")):
                with self.assertRaises(ValueError):
                    v.check(record | change)


class History(unittest.TestCase):
    def test_native_distribution_encoding(self):
        from native_history import decode, encode

        table = {bytes(28): (0, b"a" * 32), b"b" * 28: (9, bytes(32))}
        raw = encode(table)
        self.assertEqual(decode(raw), table)
        for bad in (raw + b"x", raw[:-1] + b"\x08"):
            with self.assertRaises(ValueError):
                decode(bad)

    def test_native_history_vectors(self):
        from native_history import prepare, RESULT
        from native_proofs import audit

        pairs, claims, blocks, report = prepare()
        self.assertEqual(report, json.loads(RESULT.read_bytes()))
        self.assertEqual((len(pairs), len(claims), len(blocks)), (32, 31, 31))
        self.assertEqual(sum(r["transactions"] for r in report["claims"]), 423)
        self.assertEqual([i+639 for i, (_, alt) in enumerate(pairs) if alt],
                         [647, 650, 656, 669])
        self.assertEqual(report["changed"], [646, 647, 649, 650, 655, 656, 668, 669])
        proofs = audit(pairs, claims, blocks)
        self.assertEqual(proofs, json.loads(RESULT.with_name("native-proofs.json").read_bytes()))

    def test_historical_transcript(self):
        from v2_replay import check_reconstruction, RESULTS

        folder = RESULTS.parent / "qualification"
        tables = json.loads((folder / "distributions.json").read_bytes())
        blocks = json.loads((folder / "blocks.json").read_bytes())
        rows = [table | block for table, block in zip(tables, blocks[2:], strict=True)]
        check_reconstruction(rows, tables, blocks)
        for field in ("current", "forecast", "rootSequenceSha256", "orderSha256", "issuerSha256", "issuerPools"):
            bad = deepcopy(rows)
            bad[11][field] = "00" * 32
            with self.assertRaises(ValueError):
                check_reconstruction(bad, tables, blocks)
        for bad in (blocks[1:], blocks[::-1], blocks + blocks[-1:]):
            with self.assertRaises(ValueError):
                check_reconstruction(rows, tables, bad)

    def test_registration_order_and_script_validity(self):
        import cbor2
        from v2_blocks import registrations

        def encode(certs, invalid):
            parts = [[{4: certs}], [{}], {}, invalid]
            return b"".join(map(cbor2.dumps, parts))

        a = [3, bytes(28), bytes(32)] + [0] * 7
        b = [3, b"x" * 28, bytes(32)] + [0] * 7
        body = encode(cbor2.CBORTag(258, [[4, bytes(28), 672], a]), [])
        self.assertEqual(list(registrations(body, 10)), [[10, 0, a[1].hex(), a[2].hex()]])
        self.assertEqual(list(registrations(encode([a], [0]), 10)), [])
        for bad in (encode([a, b], []), encode([a], [1]), body + b"x"):
            with self.assertRaises(ValueError):
                list(registrations(bad, 10))

    @unittest.skipUnless(os.name == "posix", "requires POSIX resource accounting")
    def test_positive_proof_clock(self):
        from v2_profile import describe, timed

        samples = []
        check = timed(int, samples)
        self.assertEqual(check("21"), 21)
        with self.assertRaises(ValueError):
            check("altered")
        self.assertEqual(len(samples), 1)
        self.assertEqual(describe([2, 1, 3, 100], 4)["medianNs"], 2)
        self.assertEqual(describe(list(range(1, 101)), 100)["p99Ns"], 99)
        with self.assertRaises(ValueError):
            describe([1], 2)

    def test_historical_proof_sizes(self):
        from collections import Counter
        import independent_v2 as second
        from v2_blocks import proofs
        from v2_receipts import check_bins

        ids = [bytes(32)]
        tx, paths = second.transactions(ids)
        root = second.commitment(1, 2, 3, tx, bytes(32))
        counts = Counter()
        proofs(ids, paths, (1, 2, 3, root), bytes(32), counts)
        self.assertEqual(counts, {71: 1})
        for bad in ([], [[71, 0]], [[71, 1], [71, 1]]):
            with self.assertRaises(ValueError):
                check_bins(Counter(), bad, 1)

    def test_first_registration_and_replacement(self):
        from v2_history import activation

        pool = bytes(28)
        first = [191116802, 0, pool.hex(), bytes(32).hex()]
        later = [191116803, 1, pool.hex(), (b"x" * 32).hex()]
        schedule = activation({}, [first, later])
        self.assertEqual(schedule[642][pool], bytes(32))
        self.assertEqual(schedule[643][pool], b"x" * 32)
        for bad in ([later, first], [first, first], [[0, *first[1:]]]):
            with self.assertRaises(ValueError):
                activation({}, bad)

    def test_invalid_issuer_position_and_weight(self):
        from io import BytesIO
        from v2_history import issuer_stream

        table = {bytes(28): (0, bytes(32))}
        for data in (b"", b"\0\1", b"\0\0"):
            with self.assertRaises(ValueError):
                issuer_stream(BytesIO(data), table, 1)


class AggregateReplay(unittest.TestCase):
    def test_missing_duplicate_truncated_and_wrong_arm(self):
        a = aggregate_replay
        good = f"aggregate_blocks={a.BLOCKS} digest={a.EXPECTED['E']}\n"
        a.receipt(good, "E")
        for bad in ("", good + good, good[:-3], good.replace(str(a.BLOCKS), "12")):
            with self.assertRaisesRegex(ValueError, "checksum"):
                a.receipt(bad, "E")
        with self.assertRaisesRegex(ValueError, "checksum"):
            a.receipt(good, "D")

    def test_incomplete_pilot_never_supplies_a_fourth_pair(self):
        folder = DATA / "interrupted-aggregate"
        observed = json.loads((folder / "observations.json").read_text())
        result = aggregate_replay.interrupted(observed)
        self.assertEqual(list(result["pairsPct"]), ["0-quiet", "1-records", "2-quiet"])
        self.assertEqual(result["unpaired"], "3-quiet-D")
        self.assertAlmostEqual(result["quietControlPeakSpreadPct"], 14.1106, places=4)
        self.assertEqual(result["status"], "incomplete")
        with self.assertRaisesRegex(ValueError, "order or digest"):
            aggregate_replay.interrupted(dict(observed, observedDigests={}))
        with self.assertRaisesRegex(ValueError, "order or digest"):
            aggregate_replay.interrupted(dict(observed, processes=observed["processes"][:-1]))
        observed["processes"][-1]["peakRss"] = -1
        with self.assertRaisesRegex(ValueError, "process counters"):
            aggregate_replay.interrupted(observed)

    def test_publish_only_completed_files_and_monitor_lines(self):
        a = aggregate_replay
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "monitor.jsonl"
            log.write_text('{"ns":1}\n{"ns":5}\n{"ns":')
            (root / "process.jsonl").write_text('{"name":"0-quiet-D"}\n')
            (root / "trial.json").write_text("{}")
            a.encode(root / "plans.cbor.gz", {})
            a.encode(root / "0-quiet-D.cbor.gz", {"name": "0-quiet-D"})
            a.checkpoint(root, 1, 4)
            first = root / "checkpoints/1"
            self.assertEqual(a.check_snapshot(first), 1)
            self.assertEqual(read_cbor(first, "monitor"), [{"ns": 1}, {"ns": 5}])
            log.write_text('{"ns":1}\n{"ns":5}\n{"ns":9}\n')
            a.encode(root / "0-quiet-E.cbor.gz", {})
            a.checkpoint(root, 2, 9)
            self.assertEqual(a.check_snapshot(first), 1)
            second = root / "checkpoints/2"
            self.assertEqual(a.check_snapshot(second), 2)
            (second / "monitor.cbor.gz").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                a.check_snapshot(second)
            (first / "process.cbor.gz").unlink()
            with self.assertRaisesRegex(ValueError, "missing"):
                a.check_snapshot(first)

    def test_monitor_must_cover_last_completed_pass(self):
        a = aggregate_replay
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for f in ["plans.cbor.gz", "trial.json", "0-quiet-D.cbor.gz", "monitor.jsonl"]:
                (root / f).touch()
            with patch.object(a.time, "monotonic", side_effect=[0, 7]):
                with self.assertRaisesRegex(RuntimeError, "no host observation"):
                    a.checkpoint(root, 1, 5)
            self.assertFalse((root / "checkpoints/1").exists())

    def test_pull_does_not_trust_incomplete_copy_or_expired_deadline(self):
        script = Path(__file__).with_name("pull_checkpoints.sh")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            destination = root / "results"
            call = ["bash", str(script), "test", "/dev/shm/aggregate", str(destination)]
            for tool, body in (
                ("ssh", "exit 0"),
                ("scp", 'for arg in "$@"\ndo dest=$arg\ndone\nmkdir "$dest/1"\necho 1 >"$dest/1/count"'),
            ):
                binary = root / tool
                binary.write_text("#!/bin/sh\n" + body + "\n")
                binary.chmod(0o700)
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"])
            for deadline, expected in [
                ("1", "Deadline reached"),
                ("4102444800", "missing or unexpected checkpoint file"),
            ]:
                result = subprocess.run(
                    [*call, deadline], env=env, capture_output=True, text=True, timeout=20
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
            self.assertTrue((destination / "1/count").exists())
            self.assertFalse((destination / "2").exists())

    def test_schedule(self):
        rows = list(aggregate_replay.schedule())
        self.assertEqual(len(set(n for n, _, _ in rows)), 8)
        self.assertEqual([m for _, m, _ in rows].count("quiet"), 6)
        for i in range(0, len(rows), 2):
            self.assertEqual(rows[i][1], rows[i + 1][1])
            self.assertEqual({s[2] for s in rows[i : i + 2]}, {"D", "E"})


class MemoryTrace(unittest.TestCase):
    def test_burst_rejects_an_incomplete_or_misaligned_sample(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            replay_burst.window([], b"")
        rows = [[replay_burst.START, 23, 0, 99, 0]]
        with patch.multiple(replay_burst, OFFSET=0, SIZE=1):
            with self.assertRaisesRegex(ValueError, "ledger sample"):
                replay_burst.window(rows, CLOCK.pack(22, 0))
            with self.assertRaisesRegex(ValueError, "different slot"):
                replay_burst.window(rows, CLOCK.pack(23, 0))

    def test_window_checks_workload_totals_and_input_order(self):
        counts = [[replay_burst.START, 1, 2, 3]]
        with self.assertRaisesRegex(ValueError, "unexpected workload"):
            replay_burst.workload(counts)
        counts[0][-1] = -1
        with self.assertRaisesRegex(ValueError, "bad block counts"):
            replay_burst.workload(counts)

    def test_counter_units_and_duplicate_fields(self):
        self.assertEqual(
            fields("VmRSS: 2 kB\nName: analyser", {"VmRSS"}), {"VmRSS": 2048}
        )
        for line in ("VmRSS: 42 MB", "VmRSS: 1 kB\nVmRSS: 2 kB", "Name: analyser"):
            with self.assertRaises(ValueError):
                fields(line, {"VmRSS"})

    def test_progress_uses_only_completed_rows(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.csv"
            self.assertIsNone(progress(path))
            path.write_bytes(b"slot\tvalue\n12\t")
            self.assertIsNone(progress(path))
            path.write_bytes(b"12\tx\n" * 1000 + b"42\tx\n123")
            self.assertEqual(progress(path), 42)

    def test_compare_both_upstream_passes(self):
        self.assertEqual(
            [x[1:] for x in BASE], [("U", "2"), ("E", "2"), ("D", "2"), ("U", "2")]
        )
        self.assertEqual([x[1:] for x in TUNED], [("E", "1.5"), ("U", "1.5")])

    def test_keep_both_baselines_and_match_tuning(self):
        def run(n):
            return dict(peakRss=n, peakHeapMiB=n, allocatedBytes=n, replayNs=500 - n)

        values = dict(
            upstream=run(100), enabled=run(120), disabled=run(110), repeat=run(125)
        )
        result = changes(values)
        self.assertEqual(len(result), 5)
        self.assertAlmostEqual(result["enabled/upstream"]["peakRssPct"], 20)
        self.assertAlmostEqual(result["enabled/repeat"]["peakRssPct"], -4)
        self.assertAlmostEqual(result["enabled/upstream"]["replayPct"], -5)
        self.assertEqual(result["enabled/disabled"]["allocationBytes"], 10)
        values["lower-enabled"] = run(90)
        with self.assertRaisesRegex(ValueError, "incomplete memory"):
            changes(values)
        values["lower-upstream"] = run(80)
        tuned = changes(values)
        self.assertEqual(tuned["lower-enabled/lower-upstream"]["peakRssPct"], 12.5)
        self.assertEqual(tuned["lower-enabled/enabled"]["peakRssPct"], -25)

    def test_separate_tuning_must_use_the_same_build_and_later_clock(self):
        def batches(plan):
            return dict(host={}, runs={n: {} for n, _, _ in plan})

        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            lower = base / "lower"
            lower.mkdir()
            for folder in (base, lower):
                (folder / "trial.json").write_bytes(b"same")
            first, second = batches(BASE), batches(TUNED)
            record = dict(pools="p", after=dict(ns=40), before=dict(ns=50))
            with patch("replay_memory.read_cbor", return_value=record), patch(
                "replay_memory.changes", return_value={"OK": True}
            ):
                self.assertTrue(compare_followup(base, first, lower, second)["OK"])
                record["before"]["ns"] = 40
                with self.assertRaisesRegex(ValueError, "unmatched"):
                    compare_followup(base, first, lower, second)
                record["before"]["ns"] = 50
                (lower / "trial.json").write_bytes(b"other")
                with self.assertRaisesRegex(ValueError, "unmatched"):
                    compare_followup(base, first, lower, second)

    def test_runtime_maxima_must_agree(self):
        row = dict(heap=dict(live=[[1, 9000], [2, 5000]], sizes=[[0, 2**20, 9500]]))
        metrics = dict(maximumResidency=9000, processSeconds=1)
        verify_heap(row, metrics, dict(major=2, peakHeapMiB=1))
        for stats in (dict(major=3, peakHeapMiB=1), dict(major=2, peakHeapMiB=0)):
            with self.assertRaises(ValueError):
                verify_heap(row, metrics, stats)
        row["heap"]["live"][0][1] -= 1
        with self.assertRaises(ValueError):
            verify_heap(row, metrics, dict(major=2, peakHeapMiB=1))

    def test_missing_or_inconsistent_process_samples(self):
        row = dict(before=dict(ns=0), after=dict(ns=9 * SECOND))
        values = dict(VmRSS=100, VmHWM=110, RssAnon=90, RssFile=10, RssShmem=0)
        samples = [
            dict(ns=i * SECOND, slot=s, **values)
            for i, s in ((1, None), (4, 11), (8, 21))
        ]

        def summary(records):
            return process_summary(records, row, dict(peakRss=110), [10, 20])

        self.assertEqual(
            summary(samples)["rssByProgress"], {"startup": 100, "640": 100, "641": 100}
        )
        self.assertIsNone(summary(samples)["nearPeakAfterNs"])
        quiet = [dict(sample, slot=None) for sample in samples]
        self.assertIsNone(
            process_summary(quiet, row, dict(peakRss=110), None)["rssByProgress"]
        )
        with self.assertRaisesRegex(ValueError, "unexpected progress"):
            process_summary(samples, row, dict(peakRss=110), None)
        caught = summary([*samples[:2], dict(samples[-1], VmRSS=109, RssAnon=99)])
        self.assertEqual(caught["nearPeakAfterNs"], 8 * SECOND)
        self.assertEqual(caught["nearPeakSlot"], 21)
        with self.assertRaisesRegex(ValueError, "sampling gap"):
            summary(samples[::2])
        for change in (
            dict(RssAnon=91),
            dict(VmHWM=99),
            dict(VmHWM=210),
            dict(slot=10),
            dict(LazyFree=200, Rss=100),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                summary([*samples[:2], dict(samples[-1], **change)])

    def test_paired_differences_are_not_differences_of_maxima(self):
        def run(n):
            return dict(peakRss=n, peakHeapMiB=n, maximumResidency=n, allocatedBytes=n)

        result = paired_summary(
            [
                dict(U=run(100), D=run(110), E=run(120)),
                dict(U=run(120), D=run(110), E=run(100)),
            ]
        )
        self.assertAlmostEqual(result["spans"]["U"]["rssRangePct"], 20)
        self.assertAlmostEqual(result["rounds"][0]["differences"]["EU"]["rssPct"], 20)
        self.assertLess(result["rounds"][1]["differences"]["EU"]["rssPct"], 0)


class Host(unittest.TestCase):
    def setUp(self):
        self.probes = read_cbor(DATA / "qualification", "probes")
        self.samples = self.probes[-1]["monitor"]
        self.runs = [self.probes[-1]["bounds"]]

    def test_local_probes(self):
        first, *rest = self.probes
        with self.assertRaisesRegex(ValueError, "headroom"):
            check_coverage(first["monitor"], [first["bounds"]], False)
        for p in rest:
            check_coverage(p["monitor"], [p["bounds"]], False)
        for p in rest[-2:]:
            with self.assertRaisesRegex(ValueError, "40 GiB"):
                verify(p["replayMonitor"], replay=True)

    def test_transient_violation(self):
        for name in (
            "swapDevices",
            "SwapTotal",
            "swapUsed",
            "swapIn",
            "swapOut",
            "throttled",
            "throttledUs",
            "memoryPressureUs",
        ):
            altered = deepcopy(self.samples)
            altered[1][name] += 1
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_coverage(altered, self.runs, False)
        self.samples[1]["memoryEvents"]["high"] += 1
        with self.assertRaisesRegex(ValueError, "memoryEvents"):
            check_coverage(self.samples, self.runs, False)

    def test_missing_interval(self):
        with self.assertRaisesRegex(ValueError, "cover"):
            check_coverage(self.samples[1:], self.runs, False)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            check_coverage(self.samples, self.runs * 2, False)
        self.samples[-1]["ns"] += 6000000000
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            check_coverage(self.samples, self.runs, False)

    def test_reject_interrupted_linux_replay(self):
        attempt = DATA / "qualification/replay-attempt1"
        samples = read_cbor(attempt, "monitor")
        windows = []
        for name, arm in list(order())[:6]:
            row = read_cbor(attempt, name)
            self.assertEqual((row["name"], row["arm"]), (name, arm))
            windows.append((row["before"], row["after"]))
        self.assertFalse((attempt / "0-upstream.cbor.gz").exists())
        self.assertFalse((attempt / "summary.json").exists())
        # The gap follows two completed passes. Neither may count as a pair.
        check_coverage(samples[:-1], windows, True)
        self.assertEqual(samples[-1]["ns"] - samples[-2]["ns"], 12809842042)
        with self.assertRaisesRegex(ValueError, "missing or out-of-order"):
            check_coverage(samples, windows, True)

    def test_steal_threshold(self):
        a, b = self.samples[0], self.samples[-1]
        b.update(cpuTicks=a["cpuTicks"] + 1000, stealTicks=a["stealTicks"] + 1)
        with self.assertRaisesRegex(ValueError, "steal"):
            verify([a, b], continuous=True)
        b["cpuTicks"] += 1
        verify([a, b], continuous=True)

    def test_reserve_siblings(self):
        self.assertEqual(cpulist("2-4,6,8-9"), [2, 3, 4, 6, 8, 9])
        item = self.samples[0]
        for change in [
            dict(cpus=[2, 2]),
            dict(siblings=[[2, 3], [2, 3]]),
            dict(siblings=[[2, 4], [3]]),
            dict(swapMax="max"),
            dict(partition="root"),
            dict(cpuMax="400000 100000"),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify([{**item, "config": {**item["config"], **change}}])

    def test_floor_is_inclusive(self):
        first = self.samples[0]
        verify([{**first, "MemAvailable": 4 * GIB}])
        with self.assertRaisesRegex(ValueError, "headroom"):
            verify([{**first, "MemAvailable": 4 * GIB - 1}])


class Trial(unittest.TestCase):
    def test_balanced_order(self):
        self.assertEqual(sorted(LAYOUTS), list(range(24)))
        self.assertCountEqual(ROUNDS, ["".join(p) for p in permutations("UDE")])
        self.assertEqual(len(set(k for k, v in order())), 22)

    def test_components_match(self):
        example = read_cbor(DATA / "relay", "components")
        base = dict(packages=example["shared"], toolchain=example["toolchain"])
        plans = dict(
            stock=base, candidate={**base, "packages": sorted(base["packages"] + [LIB])}
        )
        check_plans(plans, False)
        plans["candidate"]["packages"] = plans["candidate"]["packages"][1:]
        with self.assertRaisesRegex(ValueError, "package"):
            check_plans(plans, False)

    def test_analyser_plan(self):
        tools = {"os": "linux", "compiler-id": "ghc-9.6.7"}
        row = ["ouroboros-consensus", "4.1.0.0", "lib", ["asserts"], []]
        stock = dict(toolchain=tools, packages=[row])
        candidate = dict(
            toolchain=tools,
            packages=sorted(
                [
                    LIB,
                    [*LIB[:2], "test:commitment-tests", [], []],
                    [*row[:3], ["asserts", "commitment-bench"], []],
                ]
            ),
        )
        check_plans(dict(stock=stock, candidate=candidate), True)
        with self.assertRaisesRegex(ValueError, "package"):
            check_plans(dict(stock=stock, candidate=candidate), False)

    def test_common_process_clock(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "timing.log"
            path.write_text(
                f"""[3.252s] Started BenchmarkLedgerOps (Just "private/path") LedgerApply
replay_ns=100
[4.403s] Done
ImmutableDB tip: {FINAL}
1,200 bytes allocated in the heap
120 bytes maximum residency (1 sample)
Maximum resident set size (kbytes): 200
process_seconds=5
"""
            )
            legacy = process(path)
            path.write_text(retained_log(path))
            self.assertNotIn("private", path.read_text())
            self.assertEqual(legacy["replayNs"], 100)
            self.assertEqual(process(path, common_clock=True)["replayNs"], 1151000000)
            path.write_text(path.read_text().replace("replay_ns=100", ""))
            self.assertEqual(process(path, common_clock=True)["peakRss"], 204800)
            with self.assertRaises(ValueError):
                process(path)

    @patch("qualification_replay.BLOCKS", 2)
    def test_check_complete_p99(self):
        row = dict(
            blocks=2,
            validationP99Ns=7000,
            firstHookNs=2000,
            hookNs=2000,
            hookP99Ns=2000,
            validationNs=13000,
        )
        clocks = CLOCK.pack(5, 2000) + CLOCK.pack(6, 0)
        self.assertEqual(check_clocks(clocks, "E", [row]), 7000)
        with self.assertRaisesRegex(ValueError, "upstream hook"):
            check_clocks(clocks, "U", [row])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            check_clocks(clocks[:-1], "E", [row])
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            check_clocks(clocks, "D", [{**row, "firstHookNs": 0}])

    @patch("qualification_replay.BLOCKS", 100)
    def test_hook_diagnostics_exclude_ledger_clock(self):
        clocks = CLOCK.pack(300, 0) * 98 + CLOCK.pack(1, 850) + CLOCK.pack(0, 900)
        self.assertEqual(hook_diagnostics(clocks), (1750, 850, 900))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            hook_diagnostics(clocks[CLOCK.size :])


class NativeSnapshots(unittest.TestCase):
    def test_credential_derived_distributions(self):
        from fractions import Fraction
        from io import BytesIO
        from struct import pack
        import cbor2
        from independent_ledger import snapshot
        import v2_replay as v

        from hashlib import blake2b
        cold, vrf = b"a"*32, b"b"*32
        p, idle, excluded = blake2b(cold, digest_size=28).digest(), b"\xff"*28, b"\x03"*28
        key, replacement = blake2b(vrf, digest_size=32).digest(), b"k"*32
        credentials = [([0, p], [8, p]), ([1, p], [3, p])]

        def entry(n, amount, vrf=key):
            return [amount, Fraction(amount, 11), [], 0, vrf, [], 0, 0, 0, n, b""]

        def raw(rows=credentials, pool=None, zero=None, duplicate=False):
            registrations = [(p, pool or entry(2, 11)), (idle, zero or entry(1, 0)),
                             (excluded, entry(0, 0))]
            if duplicate:
                registrations += registrations[:1]
            def mapping(items):
                return b"\xbf" + b"".join(cbor2.dumps(x) for pair in items for x in pair) + b"\xff"
            return b"\x82" + mapping(rows) + mapping(registrations)

        active = raw()
        future = raw(pool=entry(2, 11, replacement))
        expected = {p: (11, key), idle: (0, key)}
        self.assertEqual(snapshot(active)[0], expected)
        self.assertEqual(snapshot(cbor2.dumps([{}, {}]))[0], {})
        self.assertEqual(snapshot(cbor2.dumps([{}, {idle: entry(1, 0)}]))[0], {idle: (0, key)})
        for bad in (raw(credentials[:1]), raw(credentials + credentials[:1]), raw(duplicate=True),
                    raw(pool=entry(1, 11)), raw(pool=entry(2, 11)[:-1]), raw(zero=entry(1, 1)),
                    raw([([1, p], [11, excluded])]), raw([([2, p], [11, p])]), active+b"x"):
            with self.assertRaises(ValueError):
                snapshot(bad)

        def table(k):
            return v.TABLE.pack(2, 11) + v.ROW.pack(p, 11, k) + v.ROW.pack(idle, 0, key)

        def view(a, b):
            return pack(">QQ", 9, 0) + b"".join(pack(">Q", len(x))+x for x in (a, b))

        digest = v.other.commitment(42, 9, 0, v.other.transactions([])[0], v.other.elections(
            0, v.other.Tree(expected).root, v.other.Tree({**expected, p: (11, replacement)}).root))
        header = [0, 9, None, cold, vrf] + [None]*5 + [digest]
        def replay(ledger, k=replacement):
            trace = v.BLOCK.pack(9, 0, digest) + table(key) + table(k)
            return v.compare(BytesIO(trace), [(0, header, key, [], 100)], 42,
                             signed=True, snapshots=BytesIO(ledger))

        evidence = view(active, future)
        result = replay(evidence)["epochs"][0]
        self.assertEqual(result["ledger"]["proofs"]["valid"], 4)
        self.assertEqual(result["ledger"]["proofs"]["rejected"], 28)
        self.assertEqual((result["issuerPools"], result["poolsWithoutBlocks"]), (1, 1))
        for index in (3, 4):
            original = header[index]
            header[index] = bytes(32)
            with self.assertRaisesRegex(ValueError, "wrong active issuer"):
                replay(evidence)
            header[index] = original
        for damaged in (view(future, active), view(active, active), evidence[:-1], evidence+b"x",
                        bytes(16)+evidence[16:]):
            with self.assertRaises(ValueError):
                replay(damaged)
        with self.assertRaises(ValueError):
            replay(evidence, key)

        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "resume").mkdir()
            (path / "roots.bin.ledger").write_bytes(view(active, active)+evidence)
            resumed = path / "resume/roots.bin.ledger"
            resumed.write_bytes(evidence)
            v.check_restored_snapshots(path, result)
            resumed.write_bytes(view(future, active))
            with self.assertRaises(ValueError):
                v.check_restored_snapshots(path, result)


class V2Replay(unittest.TestCase):
    def test_published_archive_retry_is_bound_to_the_upload(self):
        from hashlib import sha256
        from io import BytesIO
        from zipfile import ZipFile
        import restore_artifact as archive

        data = BytesIO()
        with ZipFile(data, "w") as output:
            output.writestr("network/ledger.csv", b"verified")
        raw = data.getvalue()
        expected = sha256(raw).hexdigest()

        def response(cmd, *, stdout, stderr):
            self.assertEqual(cmd, ["gh", "api", "repos/org/repo/actions/artifacts/11/zip"])
            error = answers.pop(0)
            stdout.write(raw if not error else b"partial" * 1000)
            return subprocess.CompletedProcess(cmd, int(bool(error)), stderr=error)

        with TemporaryDirectory() as tmp, patch.object(archive.subprocess, "run", response), \
                patch.object(archive.time, "sleep") as delay:
            path = Path(tmp) / "copy"
            answers = [b"HTTP 403"]
            with self.assertRaises(RuntimeError):
                archive.restore("org/repo", "11", expected, path)
            answers = [b""]
            with self.assertRaisesRegex(ValueError, "differs"):
                archive.restore("org/repo", "11", "0" * 64, path)
            self.assertFalse(path.exists())
            delay.assert_not_called()
            answers = [b"gh: Not Found (HTTP 404)", b""]
            archive.restore("org/repo", "11", "sha256:" + expected, path)
            delay.assert_called_once_with(5)
            self.assertEqual((path / "network/ledger.csv").read_bytes(), b"verified")
            with self.assertRaises(FileExistsError):
                archive.restore("org/repo", "11", expected, path)
            original = Path(tmp) / "original.zip"
            answers = [b"", b""]
            with self.assertRaisesRegex(ValueError, "differs"):
                archive.retrieve("org/repo", "11", "b"*64, original)
            self.assertFalse(original.exists())
            archive.retrieve("org/repo", "11", expected, original)
            self.assertEqual(original.read_bytes(), raw)
            with self.assertRaises(FileExistsError):
                archive.retrieve("org/repo", "11", expected, original)

    def test_untouched_checkpoint_control(self):
        import v2_stock_replay as stock
        import v2_replay_evidence as evidence

        record = json.loads(stock.RESULT.read_bytes())
        reports = json.loads(evidence.RECORD.read_bytes())
        stock.retained(record, reports)
        for field in ("slot", "tip", "binary", "config"):
            with patch.dict(record, {field: "other"}), self.assertRaises(ValueError):
                stock.compare(record, reports)
        with patch.dict(record["snapshot"], state="wrong"), self.assertRaises(ValueError):
            stock.compare(record, reports)
        with patch.dict(record["ledgerStats"], executionSteps=0), self.assertRaises(ValueError):
            stock.compare(record, reports)
        with patch.dict(reports["history"]["independent"]["epochs"][0], transactions=0), \
                self.assertRaisesRegex(ValueError, "epoch differs"):
            stock.retained(record, reports)
        for index in (7, 8, 12):
            wrong = deepcopy(record)
            wrong["run"]["command"][index] = "changed"
            with self.assertRaises(ValueError):
                stock.compare(wrong, reports)

    def test_two_historical_replays_use_the_combined_candidate(self):
        from hashlib import sha256
        import v2_replay_evidence as evidence

        original = json.loads(evidence.RECORD.read_bytes())
        evidence.check(original)
        for change in ("archive", "node", "observer", "checkpoint", "terminal", "promotion",
                       "unsigned", "command", "control", "toolchain", "receipt"):
            data = deepcopy(original)
            history = data["history"]
            trial = history["independent"]
            if change == "archive":
                data["archives"].pop()
            elif change in ("node", "observer"):
                for label in ("window", "history"):
                    build = data[label]["tools"]["build"]
                    if change == "node":
                        build["candidate"]["binary"] = "0" * 64
                    else:
                        build["analyser"] = "0" * 64
            elif change == "checkpoint":
                history["source"] = "native"
            elif change == "terminal":
                trial["epochs"][-1]["tip"] = "0" * 64
            elif change == "promotion":
                trial["epochs"][13]["ledger"]["forecast"]["sha256"] = "0" * 64
            elif change == "unsigned":
                trial["signed"] = True
            elif change == "command":
                history["native"]["command"][7] = "638102"
            elif change == "control":
                data["window"]["independent"]["ledgerStats"]["transactionBytes"] += 1
            elif change == "toolchain":
                history["tools"]["suiteSha256"] = "0" * 64
            elif change == "receipt":
                history["native"]["traceSha256"] = "0" * 64
            if change != "receipt":
                for name in ("window", "history"):
                    data["reports"][name] = sha256(evidence.candidate.encoded(data[name])).hexdigest()
            with self.subTest(change=change), self.assertRaises(ValueError):
                evidence.check(data)

    def test_fixed_predecessor_and_pool_shape(self):
        from io import BytesIO
        import cbor2
        import v2_predecessor as p

        for offset in (0, 4):
            cells = list(range(10))
            cells[offset] = b"v" * 32
            one = cbor2.dumps(b"p" * 28) + cbor2.dumps(cells)
            raw = b"\xbf" + one + b"\xff"
            changes = p.pool_edits(BytesIO(raw), 0, len(raw), 1, offset)
            updated = raw
            for pos, old, new in reversed(changes):
                self.assertEqual(updated[pos:pos + len(old)], old)
                updated = updated[:pos] + new + updated[pos + len(old):]
            cells.insert(offset + 1, [])
            self.assertEqual(cbor2.loads(updated), {b"p" * 28: cells})
            duplicate = raw[:-1] + one + b"\xff"
            with self.assertRaisesRegex(ValueError, "duplicate"):
                p.pool_edits(BytesIO(duplicate), 0, len(duplicate), 2, offset)
            with self.assertRaisesRegex(ValueError, "wrong pool record"):
                p.pool_edits(BytesIO(updated), 0, len(updated), 1, offset)
            with self.assertRaisesRegex(ValueError, "wrong end"):
                p.pool_edits(BytesIO(raw), 0, len(raw) + 1, 1, offset)
        for variant in p.EXPECTED:
            with self.assertRaisesRegex(ValueError, "wrong predecessor"):
                p.project(raw, variant)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "tables").write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "tables"):
                p.stage(folder, folder / "copy")
            self.assertFalse((folder / "copy").exists())

    def test_predecessor_results_and_provenance(self):
        import v2_import_replay as replay
        import v2_predecessor as p

        data = replay.reference()
        self.assertEqual(data["projected"]["stateSha256"], p.PROJECTED)
        self.assertEqual(data["projected"]["tablesSha256"], p.TABLES)
        self.assertEqual(data["tools"], p.TOOLS)
        self.assertEqual({k: [v["position"], v["error"]] for k, v in data["controls"].items()}, p.ERRORS)
        expected = json.loads(p.RESULT.with_name("distributions.json").read_bytes())[0]
        self.assertEqual(data["views"]["forecast"]["root"], expected["current"])
        raw = p.RESULT.parent / "predecessor"
        for name, (position, error) in p.ERRORS.items():
            self.assertIn(f'DeserialiseFailure {position} "{error}', (raw / (name + ".log")).read_text())
        for version in ("11.1.0", "11.2.4"):
            self.assertEqual(p.ledger_stats(raw / (version + ".tsv")), data["matched"]["stats"])
            log = (raw / (version + ".log")).read_text()
            self.assertIn(" LedgerApply", log)
            self.assertIn("] Done", log)
            self.assertIn(data["matched"]["tip"], log)
        record = dict(source="converted-639", checkpoint=p.START, tools={"id": "candidate"},
                      predecessorSha256=p.digest(p.RESULT), native={})
        with patch.object(replay, "validate") as check:
            replay.check_record(record, ".", record["tools"])
            check.assert_called_once_with({}, ".", record["tools"], count=638103, start=191116786)
            for field, bad in (("source", "native"), ("checkpoint", 191116785),
                               ("tools", {}), ("predecessorSha256", "0" * 64)):
                with self.assertRaises(ValueError):
                    replay.check_record({**record, field: bad}, ".", record["tools"])

    def test_legacy_csv_version_is_explicit(self):
        from io import StringIO
        import v2_replay as v

        old = v.COLUMNS[:5] + v.COLUMNS[7:]
        chain = [(640, [1, 6], b"k", [b"id"], 502)]
        data = "\t".join(old) + "\n" + "\t".join(map(str, [6, 2] + [0] * 11 + [502, 1, 120, 3]))
        self.assertEqual(list(v.observations(StringIO(data), chain, 4, columns=old)), chain)
        with self.assertRaisesRegex(ValueError, "CSV columns"):
            list(v.observations(StringIO(data), chain, 4))
        with self.assertRaisesRegex(ValueError, "missing or extra"):
            list(v.observations(StringIO(data + "\t0"), chain, 4, columns=old))

    def test_link_time_codec_and_module(self):
        import v2_replay as v

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = root / v.MODULE_PATH
            module.parent.mkdir(parents=True)
            module.write_bytes((v.ROOT / "devnet/v2/Commitment.hs").read_bytes())
            for tool in ("honest", "v2-analyser"):
                if tool == "v2-analyser":
                    subprocess.run(["git", "apply", "--include=" + str(module.relative_to(root / "consensus")),
                                    v.ROOT / "readiness/v2-replay.patch"], cwd=root / "consensus", check=True)
                    self.assertEqual(v.digest(module), v.OBSERVER_PIN)
                plan = tool + ".plan.json"
                (root / tool).write_bytes(tool.encode())
                (root / plan).write_bytes(plan.encode())
                (root / (tool + ".inputs")).write_text(
                    f"{v.CODEC}  {v.CODEC_PATH}\n{v.digest(module)}  {v.MODULE_PATH}\n"
                    f"{v.digest(root / tool)}  {tool}\n{v.digest(root / plan)}  {plan}\n")
            full = v.build_inputs(root)
            self.assertEqual(full["codec"], v.CODEC)
            self.assertEqual(set(v.build_inputs(root, analyser=False)["receipts"]), {"honest"})
            for path in filter(Path.is_file, root.iterdir()):
                original = path.read_bytes()
                path.write_bytes(original.replace(v.CODEC.encode(), b"0"*64)
                                 if path.suffix == ".inputs" else original + b"!")
                with self.subTest(path=path.name), self.assertRaisesRegex(ValueError, "decoder"):
                    v.build_inputs(root)
                path.write_bytes(original)
            for name, old, replacement in (("honest", v.PIN, v.OBSERVER_PIN),
                                            ("v2-analyser", v.OBSERVER_PIN, v.PIN)):
                path = root / (name + ".inputs")
                original = path.read_text()
                path.write_text(original.replace(old, replacement))
                with self.assertRaisesRegex(ValueError, name):
                    v.build_inputs(root)
                path.write_text(original)

    def test_ledger_csv_and_disk_order(self):
        from io import StringIO
        import v2_replay as v

        chain = [(0, [0, 21], b"a", [], 895), (1, [1, 37], b"b", [b"t"], 981)]
        header = "\t".join(v.COLUMNS)
        rows = [[21, 21] + [1] * 13 + [895, 0, 0, 0],
                [37, 16] + [2] * 13 + [981, 1, 80, 100]]

        def join(data, blocks=chain, prior=None, first=header):
            lines = ["\t".join(map(str, row)) for row in data]
            return list(v.observations(StringIO("\n".join([first, *lines])), blocks, prior))

        self.assertEqual(join(rows), chain)
        bad_origin = deepcopy(rows)
        bad_origin[0][1] = 0
        with self.assertRaises(ValueError):
            join(bad_origin)
        self.assertEqual(join(rows[1:], chain[1:], 21), chain[1:])
        for changed in (rows[:1], rows + rows[:1], rows[::-1], [rows[0][:-1], rows[1]]):
            with self.assertRaises(ValueError):
                join(changed)
        for index in (0, 1, 15, 16, 17, 18):
            changed = deepcopy(rows)
            changed[0][index] += 1
            with self.assertRaises(ValueError):
                join(changed)
        with self.assertRaises(ValueError):
            join(rows[1:], chain[1:], 20)
        with self.assertRaises(ValueError):
            join(rows, first=header.replace("slotGap", "epoch"))

    def test_signed_archive_and_broken_transcripts(self):
        from io import BytesIO
        from check_independent import read
        from election_trial import decode_block
        import v2_replay as v

        trial = read("network")
        genesis = trial["genesis"]
        keys = genesis["extraConfig"]["stakePools"]["data"]

        def table(field):
            entries = sorted((bytes.fromhex(p), val[field], bytes.fromhex(keys[p]["vrf"]))
                             for p, val in trial["snapshot"]["pools"].items())
            header = v.TABLE.pack(len(entries), sum(n for _, n, _ in entries))
            return header + b"".join(v.ROW.pack(*entry) for entry in entries)

        tables = [table(f) for f in ("stakeGo", "stakeGo", "stakeSet", "stakeMark")]
        stream = bytearray()
        chain = []
        previous = None
        for block in trial["chain"]:
            header, key, ids = decode_block(block)
            epoch = header[1] // genesis["epochLength"]
            stream += v.BLOCK.pack(header[1], epoch, header[10])
            if epoch != previous:
                stream += tables[epoch] + tables[epoch + 1]
            previous = epoch
            chain.append((epoch, header, key, ids, len(block)))

        def compare(data):
            return v.compare(BytesIO(data), chain, genesis["networkMagic"], signed=True)

        self.assertEqual([r["epoch"] for r in compare(stream)["epochs"]], [0, 1, 2])
        for bad in (stream[:-1], stream + b"?", stream[v.BLOCK.size:]):
            with self.assertRaises(ValueError):
                compare(bad)
        for offset in (7, 15, 27, 63, 68):
            broken = stream.copy()
            broken[offset] ^= 1
            with self.assertRaises(ValueError):
                compare(broken)

        # Reuse the known transcript but supply the anchor separately, as on mainnet.
        initial = "13" * 32
        unsigned = [(e, h[:10], key, ids, width) for e, h, key, ids, width in chain]
        unsigned[0][1][2] = bytes.fromhex(initial)
        result = v.compare(BytesIO(stream), unsigned, genesis["networkMagic"],
                           signed=False, parent=initial, check_paths=True)
        total = sum(len(entry[3]) for entry in unsigned)
        self.assertGreater(total, 0)
        for field, expected in (("valid", total), ("rejected", 5 * total)):
            self.assertEqual(sum(r["paths"][field] for r in result["epochs"]), expected)
        with self.assertRaisesRegex(ValueError, "disconnected"):
            v.compare(BytesIO(stream), unsigned, genesis["networkMagic"], signed=False)

    def test_native_window_provenance(self):
        import v2_window as w
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in w.FILES.values():
                (root / name).write_text(name)
            log = root / "analyser.log"
            log.write_text("[11s] Started BenchmarkLedgerOps LedgerApply\n[45s] Done\n")
            tools = dict(build=dict(analyser="a" * 64))
            native = dict(networkMagic=w.MAGIC, exit=0, analyserSha256="a" * 64,
                          configSha256=w.pins()["config/mainnet-config.json"],
                          command=["v2-analyser", "--config", "mainnet-config.json", "--db", "db",
                                   "--in-mem", "--num-blocks-to-process", "55547",
                                   "--benchmark-ledger-ops", "--out-file", "ledger.csv",
                                   "--analyse-from", "205977556", "+RTS", "-N1", "-T", "-s",
                                   "-A32m", "-M11000m", "-RTS"])
            native.update({k: w.digest(root / name) for k, name in w.FILES.items()})
            w.validate(native, root, tools)
            for field in ("exit", "networkMagic", "analyserSha256", "configSha256", *w.FILES):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    w.validate({**native, field: "changed"}, root, tools)
            for index, arg in ((7, "55546"), (8, "--reapply"), (12, "205977555")):
                wrong = deepcopy(native)
                wrong["command"][index] = arg
                with self.assertRaises(ValueError):
                    w.validate(wrong, root, tools)
            log.write_text(" LedgerReapply\n[45s] Done\n")
            native.update(logSha256=w.digest(log))
            with self.assertRaisesRegex(ValueError, "full validation"):
                w.validate(native, root, tools)

    def test_window_stock_statistics(self):
        import v2_window as w
        with TemporaryDirectory() as tmp:
            csv = Path(tmp) / "ledger.csv"
            row = [21, 21] + [1] * 13 + [895, 1, 83, 402]

            def stats(data):
                csv.write_text("fields\n" + "\t".join(map(str, data)) + "\n")
                return w.ledger_stats(csv)
            expected = stats(row)
            for index in range(19):
                changed = row.copy()
                changed[index] += 1
                self.assertEqual(stats(changed) == expected, 2 <= index < 15)

    def test_window_requires_complete_promotion(self):
        import v2_window as w
        reference = json.loads(w.SCAN.read_bytes())
        checkpoint = json.loads(w.RESULT.read_bytes())
        roots = checkpoint["proofs"]["roots"] + ["a", "b", "c"]
        rows = []
        for i, (epoch, original) in enumerate(reference.items()):
            txs = original["transactions"]
            pair = roots[i:i+2]
            ledger = dict(current=checkpoint["current"] if i == 0 else rows[-1]["ledger"]["forecast"],
                          forecast=checkpoint["forecast"] if i == 0 else {"sha256": str(i)},
                          proofs=checkpoint["proofs"] if i == 0 else
                          dict(roots=pair, valid=5616, rejected=7 * 5616))
            rows.append(dict(**original, epoch=int(epoch), firstSlot=original["first"][1],
                             lastSlot=original["last"][1], tip=original["last"][2],
                             ledger=ledger, current=pair[0], forecast=pair[1],
                             pools=2809, forecastPools=2807,
                             poolsWithoutBlocks=2809 - original["issuerPools"],
                             paths=dict(valid=txs, rejected=5 * txs)))
        w.compare_window(rows, reference, checkpoint)
        for bad in (rows[:-1], rows[::-1], rows + rows[-1:]):
            with self.assertRaises(ValueError):
                w.compare_window(bad, reference, checkpoint)
        for target, change in ((rows[2], dict(issuerSha256="wrong")),
                               (rows[1]["ledger"], dict(current={"sha256": "wrong"})),
                               (rows[1]["ledger"]["proofs"], dict(valid=5615)),
                               (rows[3]["paths"], dict(rejected=0)),
                               (rows[2], dict(poolsWithoutBlocks=0))):
            with patch.dict(target, change), self.assertRaises(ValueError):
                w.compare_window(rows, reference, checkpoint)


class V2Bounds(unittest.TestCase):
    def test_same_candidate_for_both_private_trials(self):
        import election_fork
        import v2_bounds as audit
        import v2_network

        identity = dict(binary="a"*64, plan="b"*64)
        fork = dict(build=dict(candidate=identity), cli="c"*64, rollbackBlocks=4)
        network = dict(candidate=identity, cli=fork["cli"], outputs=50_000, demandRows=96,
                       blocksByEpoch=[82, 80, 2])
        args = [Path(k) for k in ("build", "fork", "relays")]
        with patch.object(election_fork, "recheck", return_value=fork), \
                patch.object(v2_network, "recheck", return_value=network), \
                patch.object(audit, "digest", return_value="d"*64):
            self.assertEqual(audit.link_private(identity, *args)["rollbackBlocks"], 4)
            for field in identity:
                changed = {**identity, field: "0"*64}
                with self.assertRaises(ValueError):
                    audit.link_private(changed, *args)
                with patch.dict(network, candidate=changed), self.assertRaises(ValueError):
                    audit.link_private(identity, *args)
            with patch.dict(fork, cli="0"*64), self.assertRaises(ValueError):
                audit.link_private(identity, *args)

    def test_replay_link_requires_original_observations(self):
        from hashlib import sha256
        import v2_bounds as audit
        import v2_replay as replay

        root = Path("fixture")
        build, output, db, prep, config = [root / name for name in
                                           ("build", "out", "db", "prep", "config.json")]
        files = {prep / "prepare.log": b"prepare", config: b"config", output / "summary.json": b"ok"}
        files.update({build / name: name.encode() for name in
                      ("honest", "honest.plan.json", "v2-analyser", "v2-analyser.plan.json")})

        def digest(p):
            return sha256(files[p]).hexdigest()

        native = dict(logSha256=digest(prep / "prepare.log"), configSha256=digest(config))
        identities = {p.name: digest(p) for p in files if p.parent == build}
        record = dict(native=native, build=identities, inputs=replay.input_record(identities))
        files[prep / "native.json"] = json.dumps(native).encode()
        files[output / "run.json"] = json.dumps(record).encode()
        candidate = dict(binary=identities["honest"], plan=identities["honest.plan.json"])

        def link():
            return audit.link_replay(candidate, build, output, db, prep, config)

        with patch.object(Path, "read_bytes", lambda p: files[p]), \
                patch.object(audit, "digest", digest), \
                patch.object(audit, "build_inputs", return_value=record["inputs"]), \
                patch.object(replay, "verify_mainnet", return_value=b"ok") as verify:
            self.assertEqual(link(), digest(output / "summary.json"))
            verify.assert_called_once_with(output, db, record)
            with patch.object(audit, "build_inputs", return_value={}), self.assertRaises(ValueError):
                link()
            for path in (prep / "prepare.log", config, output / "summary.json",
                         *(build / name for name in identities)):
                with self.subTest(path=path), patch.dict(files, {path: b"changed"}):
                    with self.assertRaises(ValueError):
                        link()
            with patch.dict(candidate, binary="0" * 64), self.assertRaises(ValueError):
                link()
            verify.side_effect = FileNotFoundError("missing observer trace")
            with self.assertRaises(FileNotFoundError):
                link()

    def test_replay_commands_reject_fallback(self):
        import v2_replay as replay

        base = ["analyser", "--config", "config", "--db", "db", "--in-mem"]
        prep = base + ["--store-ledger", str(replay.START), "--full-ledger-validation",
                       "+RTS", "-N1", "-T", "-RTS"]
        scan = base + ["--num-blocks-to-process", str(replay.COUNT), "--benchmark-ledger-ops",
                       "--out-file", "analysis/ledger.csv", "--analyse-from", str(replay.START),
                       "+RTS", "-N1", "-T", "-s", "-RTS"]
        record = dict(native=dict(command=prep), command=scan)
        replay.validate_commands(record)
        for path, index, replacement in (("native", 8, "--reapply"), ("native", 7, "0"),
                                         ("trial", 7, "1"), ("trial", 12, "1"),
                                         ("trial", 8, "--reapply")):
            altered = deepcopy(record)
            (altered["native"] if path == "native" else altered)["command"][index] = replacement
            with self.assertRaises(ValueError):
                replay.validate_commands(altered)

    def test_host_reuse_and_order_effects(self):
        from fractions import Fraction
        import v2_bounds as v

        # Repeating the same two hosts gives eight trials, still only two hosts.
        pairs = [dict(host=host, first=arm, delta=dict.fromkeys(v.LIMITS, Fraction(index, 2)))
                 for host in ("A", "B") for arm, index in zip(v.ARMS * 2, (0, 1, 0, 1))]
        self.assertTrue(v.bounds([p["delta"] for p in pairs])["syncPercent"]["belowLimit"])
        diagnostic = v.host_sensitivity(pairs)
        self.assertIsNone(diagnostic["boundsOnHostMedians"]["syncPercent"]["upper"])
        for h in diagnostic["hosts"]:
            self.assertEqual(h["center"]["syncPercent"], Fraction(1, 4))
            self.assertEqual(h["firstArm"]["stock"]["syncPercent"], 0)
            self.assertEqual(h["firstArm"]["candidate"]["syncPercent"], Fraction(1, 2))

    def test_nearest_rank_and_exact_upper(self):
        from fractions import Fraction
        import v2_bounds as v

        self.assertEqual([v.design(Fraction(p, 10))["pairs"] for p in (7, 8, 9)], [72, 28, 16])
        self.assertEqual(v.p99([999] + [1] * 99, 100), 1)
        self.assertEqual(v.p99([999, 998] + [1] * 98, 100), 998)
        for bad in ([1], [1, True], [1, 0], [1, 1.1]):
            with self.assertRaises(ValueError):
                v.p99(bad, 2)
        control = dict(syncNs=10**20, rssBytes=10**20, forgeNs=123, validationNs=234)
        on = dict(syncNs=101 * 10**18, rssBytes=102 * 10**18,
                  forgeNs=1_000_123, validationNs=1_000_234)
        equal = v.effects(control, on)
        self.assertEqual(equal, v.LIMITS)
        below = v.effects(control, {k: x - 1 for k, x in on.items()})
        self.assertEqual(below["syncPercent"], Fraction(10**18 - 1, 10**18))
        for result in v.bounds([below] * 7 + [equal]).values():
            self.assertEqual(result["rank"], 7)
            self.assertEqual(result["coverage"], 247 / 256)
            self.assertEqual(result["observedMisses"], 1)
            self.assertTrue(result["belowLimit"])
        for result in v.bounds([below] * 6 + [equal] * 2).values():
            self.assertFalse(result["belowLimit"])
        for result in v.bounds([below] * 4).values():
            self.assertIsNone(result["upper"])
            self.assertFalse(result["belowLimit"])

    def test_full_schedule_and_no_pooling(self):
        import v2_bounds as v

        # Shift genuine host probes in time to exercise the collector format.
        # Durations and pair outcomes here are completely synthetic.
        sample = read_cbor(DATA / "qualification", "probes")[-1]
        a, b = sample["bounds"]
        meta = {k: a["config"][k] for k in ("arch", "cpu", "kernel", "governors")}
        work = dict(forged=100, validated=100, pairsPerHost={"test": 4})
        plan = dict(source=v.PIN, seed="0" * 64, pilot="1" * 64,
                    hardware=dict(test=dict(hosts=["a", "b"], **meta)),
                    workloads=dict(steady=dict(input="2" * 64, **work),
                                   burst=dict(input="3" * 64, **work)),
                    builds=dict(stock=dict(binary="4" * 64, plan="5" * 64),
                                candidate=dict(binary="6" * 64, plan="7" * 64)))
        rows = []
        for i, key in enumerate(v.schedule(plan)):
            group, name, host, index, arm = key
            shift = 10**11 * i
            before, after = [dict(s, ns=s["ns"] + shift) for s in (a, b)]
            start = before["ns"]
            slow = name == "burst" and arm == "candidate"
            rows.append(dict(key=list(key), status="ok", build=plan["builds"][arm],
                             input=plan["workloads"][name]["input"], receipt=f"{i:064x}",
                             before=before, after=after,
                             monitor=[dict(s, ns=s["ns"] + shift) for s in sample["monitor"]],
                             sync=[start, start + 1_000_000], peakRssBytes=123456,
                             forgeNs=[1_000_001 if slow else 1] * 100, validationNs=[1] * 100))
        result = v.evaluate(plan, rows)
        self.assertFalse(result["allBoundsBelowLimits"])
        self.assertEqual([s["belowLimits"] for s in result["strata"]], [True, False])
        for modification in (dict(status="timeout"), dict(input="9" * 64), dict(build={}),
                             dict(receipt=rows[0]["receipt"]), dict(monitor=[]),
                             dict(forgeNs=[1]), dict(key=rows[0]["key"])):
            changed = rows[:-1] + [{**rows[-1], **modification}]
            with self.assertRaises(ValueError):
                v.evaluate(plan, changed)
        for bad in (rows[:-1], rows + rows[:1], rows[::-1]):
            with self.assertRaises(ValueError):
                v.evaluate(plan, bad)


class Sustained(unittest.TestCase):
    def test_selection_and_budget(self):
        import sustained as s
        rows, _, offset = s.window()
        self.assertEqual((offset, len(rows), rows[0][0], rows[-1][0]),
                         (90112, 4096, 192940973, 193025577))
        self.assertEqual(s.totals(rows), (81470353, 56560, 77973851, 13814211779904))
        self.assertEqual(s.reference()["steps"]["p99"], 19873748732)
        plan = s.layout(rows)
        self.assertEqual([sum(tx.script == k for tx in plan) for k in (s.SUM, s.HASH)],
                         [10627, 10626])
        self.assertEqual(sum(p.deposit for p in plan), 3578)
        self.assertLessEqual(abs(sum(p.script is not None for p in plan)*s.BUDGET[1]
                                 - s.totals(rows)[3]), s.BUDGET[1]//2)
        self.assertEqual(len({t.datum for t in plan if t.script == s.HASH}), 10626)
        with self.assertRaisesRegex(ValueError, "cost model"):
            s.check_model([])

    def test_signed_spends_and_corruption(self):
        import sustained as s
        import cbor2
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization

        # Test the codec and checks without installing cardano-cli. The live trial pins
        # the whole cost model and requires node evaluation of both compiled programs.
        rows = s.window()[0][:12]
        model = [7]
        key = s.Ed25519PrivateKey.generate()
        secret = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                   serialization.NoEncryption())
        source = (b"\x60" + s.digest(key.public_key().public_bytes_raw(), 28)).hex()
        base = bytes(57).hex()
        amount = 10**12
        with TemporaryDirectory() as tmp, patch.object(s, "window", return_value=(rows, s.totals(rows), 0)), \
                patch.object(s, "MODEL", s.sha256(cbor2.dumps(model)).hexdigest()):
            root = Path(tmp)
            path = root / "utxo-keys/utxo1/utxo.skey"
            path.parent.mkdir(parents=True)
            s.write(path, dict(cborHex=cbor2.dumps(secret).hex()))
            template = root / "shelley-genesis.json"
            s.write(template, dict(extraConfig=dict(initialFunds=dict(data={source: amount}),
                                                   stakeCredentials=dict(data={base[-56:]: "pool"}))))
            keys = s.fund(root, rows)
            batches, bad = s.build(root, (source, base, amount), model, rows, keys)
            record = dict(traffic=s.sha256(s.HISTORY.read_bytes()).hexdigest(), model=model,
                          template=s.read(template), batches=[[t.txid for t in b] for b in batches])

            def replay(change=None):
                audit = s.Audit()
                audit.check_batches(record)
                audit.observed.append((0, 0, 900, 0, 4, 0))
                for i, batch in enumerate(batches):
                    parsed = [cbor2.loads(t.tx) for t in batch]
                    if i == 0 and change:
                        change(parsed)
                    audit.block(b"test", [i+1, i+1, 0, 0, 0, 0, 100], [t[0] for t in parsed],
                                [t[1] for t in parsed], {j:t[3] for j,t in enumerate(parsed) if t[3]},
                                record["batches"][i])
                audit.observed.extend((i, 1, 900, 0, 4, 0) for i in range(len(batches)+1, len(batches)+9))
                return audit.finish()["workload"]

            result = replay()
            self.assertEqual(result["freshInputs"], len(keys))
            self.assertEqual(result["blockLag"]["maximum"], 1)
            self.assertTrue(all(result["scriptCounts"].values()))

            def different_budget(parsed):
                (redeemer,) = parsed[1][1][5].values()
                redeemer[1][1] -= 1

            def different_input(parsed):
                parsed[1][0][0] = parsed[0][0][0]

            def different_datum(parsed):
                parsed[0][0][1][0][2][1] = cbor2.CBORTag(24, b"\x00")

            def different_script(parsed):
                parsed[1][1][6] = {s.HASH}

            def invalid_signature(parsed):
                parsed[1] = cbor2.loads(bad.tx)

            for mutate in (different_budget, different_input, different_datum, different_script):
                with self.subTest(change=mutate.__name__), self.assertRaises(ValueError):
                    replay(mutate)
            with self.assertRaises(InvalidSignature):
                replay(invalid_signature)
            record["batches"][0].pop()
            with self.assertRaisesRegex(ValueError, "historical demand"):
                replay()

    def test_cutoff_undercount(self):
        from struct import iter_unpack
        import sustained as s
        raw = s.HISTORY.with_name("sustained-cutoff.bin").read_bytes()
        observed = [(slot, 0, width, n, 0, 0) for slot, width, n in iter_unpack(">3I", raw)]
        self.assertEqual((len(observed), observed[-1][0], sum(r[3] for r in observed)),
                         (4105, 135661, 44870))
        self.assertEqual(s.backlog(s.window()[0], observed),
                         dict(peak=12557, afterDemand=11937, afterEightMore=11690, extraBlocks=0))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            s.backlog(s.window()[0], observed[:-1])

    def test_retained_adoption_series(self):
        import sustained_evidence as e
        import zstandard
        manifest = e.run.read(e.ROOT / "evidence.json")
        runs = e.check(manifest)
        self.assertEqual(runs["pilot"]["workload"]["backlog"]["extraBlocks"], 654)
        for name, report in runs.items():
            series = zstandard.ZstdDecompressor().decompress((e.ROOT / (name + ".bin.zst")).read_bytes())
            samples = manifest[name]["samples"]
            blocks = list(e.sustained.OBS.iter_unpack(series))
            self.assertEqual(sum(block[3] for block in blocks), 56560)
            with self.assertRaisesRegex(ValueError, "changed adoption"):
                e.run.verify_trace(report, series[:-1])
            with self.assertRaisesRegex(ValueError, "missing progress"):
                e.check_progress(samples[:-1], blocks, report["perEpoch"])
            bad = [dict(s) for s in samples]
            bad[1]["included"] += 1
            with self.assertRaisesRegex(ValueError, "inconsistent submission"):
                e.check_progress(bad, blocks, report["perEpoch"])
        with self.assertRaisesRegex(ValueError, "different summary"):
            e.verify_series("pilot", manifest["pilot"] | dict(summarySha256="0"*64), None)
        with self.assertRaisesRegex(ValueError, "wrong candidate"):
            e.run.verify(runs["candidate"], dict(binary="a"*64, plan="b"*64), e.run.FULL)

    def test_sustained_archives_require_original_zips(self):
        import sustained_evidence as e
        manifest = e.run.read(e.ROOT / "evidence.json")
        with TemporaryDirectory() as tmp, patch.object(e, "retrieve") as online:
            folder = Path(tmp)
            for item in manifest["archives"]:
                (folder / (item["name"] + ".zip")).write_text(item["name"])
            with self.assertRaisesRegex(ValueError, "changed archive"):
                e.check(manifest, zips=folder)
            with self.assertRaisesRegex(ValueError, "one archive source"):
                e.check(manifest, True, zips=folder)
            online.assert_not_called()

    def test_boundary_at_demand_cutoff(self):
        import sustained_evidence as e
        rows = e.sustained.selection(True)[0]
        height = len(rows) + 8
        observed = [(i, 1, 900, 0) for i in range(height+1)]
        epochs = [dict(blocks=height), dict(blocks=1)]
        samples = [dict(height=i, sent=0, included=0) for i in (0, height, height)]
        e.check_progress(samples, observed, epochs, burst=True)
        with self.assertRaisesRegex(ValueError, "missing progress"):
            e.check_progress(samples[:-1], observed, epochs, burst=True)

    def test_burst_anchor(self):
        import sustained as s
        rows, _, offset = s.selection(True)
        self.assertEqual((offset, len(rows), rows[0][0], rows[-1][0]),
                         (92709, 1024, 192994075, 193015096))
        self.assertEqual(s.totals(rows), (52932385, 34545, 52070541, 9891104140121))
        for i, r in enumerate(s.window()[0][2560:], 2560):
            if r[3] >= 2 and (r[5] + s.BUDGET[1]//2)//s.BUDGET[1] >= r[3]-1:
                self.assertEqual(i, s.BURST_START)
                break
        self.assertEqual(sum(p.script is not None for p in s.layout(rows)), 15217)

    def test_burst_partition(self):
        import v2_burst as b
        import zstandard

        folder = b.sustained.HISTORY.parent / "burst"
        pilot = b.run.read(folder / "pilot.json")
        raw = zstandard.ZstdDecompressor().decompress((folder / "pilot.bin.zst").read_bytes())
        observed = b.run.verify_trace(pilot, raw, burst=True)
        b.verify(pilot, observed, "partition", b.PILOT, None)
        self.assertEqual(pilot["rollbackBlocks"], 65)
        for change in (dict(rollbackBlocks=0), dict(discardedRoots=pilot["roots"]),
                       dict(signedCommitments=True), dict(postRestartDemand=pilot["workload"]["adopted"])):
            with self.assertRaises(ValueError):
                b.verify(pilot | change, observed, "partition", b.PILOT, None)

    def test_burst_rejections_and_signed_partition(self):
        import sustained_evidence as e
        folder = e.ROOT.with_name("burst")
        trials = e.check(e.run.read(folder / "evidence.json"), burst=True)
        build = e.run.read(e.run.COMBINED)["manifest"]["tools"]["build"]["candidate"]
        for name, height in (("missing", 681), ("incorrect", 633)):
            summary = trials[name]
            self.assertEqual(summary["validatedBlocks"], height)
            trace = e.zstandard.ZstdDecompressor().decompress((folder / (name+".bin.zst")).read_bytes())
            observed = list(e.sustained.OBS.iter_unpack(trace))
            bad = summary["firstInvalid"]
            for change in (dict(validatedBlocks=height+1), dict(validatedScripts=summary["scripts"]),
                           dict(firstInvalid=bad | dict(supplied=bad["expected"])),
                           dict(relayTip=summary["relayTip"] | dict(hash=bad["hash"])),
                           dict(controlBinary=build["binary"]), dict(expectedBoundaryProofs=[])):
                with self.subTest(mode=name, change=change), self.assertRaises(ValueError):
                    e.v2_burst.verify(summary | change, observed, name, e.run.FULL, build)
        signed = trials["partition"]
        self.assertEqual((signed["rollbackBlocks"], signed["postRestartDemand"]["transactions"]["total"]),
                         (77, 7874))

    def test_snapshot_policy_and_late_reopening(self):
        import snapshot_pressure as p

        root = p.sustained.HISTORY.parent / "sustained"
        observed = p.compare()
        self.assertEqual([observed[key]["completed"] for key in ("stock", "sensitivity", "extended")],
                         [37, 6, 11])
        self.assertEqual([observed[key]["slowRetries"] for key in ("stock", "sensitivity", "extended")],
                         [6, 0, 1])
        self.assertFalse(observed["sensitivity"]["scriptsAfterRestart"])
        self.assertTrue(observed["extended"]["scriptsAfterRestart"])
        self.assertEqual(observed["extended"]["demand"], 101369)
        self.assertEqual(observed["signed-extended"]["completed"], 10)
        self.assertEqual(observed["signed-extended"]["demand"], 101369)
        self.assertEqual([r["completedWritesAtRetryAdoption"] for r in observed.values()],
                         [[32, 32, 33, 34, 35, 36], [], [7], [6, 8]])
        raw = p.zstandard.ZstdDecompressor().decompress((root / "sensitivity.bin.zst").read_bytes())
        sample = p.read(root / "sensitivity-snapshots.json")
        report = p.read(root / "sensitivity.json")
        with self.assertRaisesRegex(ValueError, "no observed traffic"):
            p.run.verify_trace(report, raw)
        for change in (dict(edges=sample["edges"][1:]), dict(policy=None),
                       dict(settings=p.DEFAULT), dict(retries=[dict(tx="fake", height=0, time=sample["first"])])):
            with self.assertRaises(ValueError):
                p.check(sample | change, report, raw, p.EPOCH)
        with self.assertRaisesRegex(ValueError, "incorrect restart coverage"):
            p.verify(report | dict(trafficAfterReopening=True), raw, sample)
        longer = p.read(root / "extended.json")
        for change in (dict(networkMagic=1), dict(pools=1), dict(firstStakeChange=0),
                       dict(traffic="f"*64), dict(linkBytes=0), dict(relayPeakKiB=[1])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                p.run.verify_demand(longer | change, p.run.FULL, extended=True)

    def test_signed_restart_proofs_and_trace(self):
        import sustained_evidence as e
        evidence = e.run.read(e.ROOT / "evidence-extended.json")
        reports = e.check(evidence, extended=True)
        signed = reports["signed-extended"]
        self.assertEqual(signed["postRestartDemand"]["transactions"]["total"], 65522)
        self.assertEqual(signed["offlineDemand"]["transactions"]["total"], 2269)
        self.assertEqual(sum(p["valid"] for p in signed["boundaryProofs"]), 63250)
        self.assertEqual(sum(p["rejected"] for p in signed["boundaryProofs"]), 442750)
        build = e.run.read(e.run.COMBINED)["manifest"]["tools"]["build"]["candidate"]
        with self.assertRaisesRegex(ValueError, "different extended receipt"):
            e.verify_extended("signed-extended", evidence["signed-extended"] |
                              dict(snapshotsSha256=evidence["extended"]["snapshotsSha256"]), build)
        for change in (dict(plan="f"*64), dict(boundaryProofs=signed["boundaryProofs"][:-1]),
                       dict(postRestartDemand=signed["offlineDemand"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                e.run.verify(signed | change, build, e.run.FULL, extended=True)


class NodeClocks(unittest.TestCase):
    @staticmethod
    def fixture():
        import v2_clock as c
        key = "a"*64
        block = key + "@4"
        validation = [[c.PUSH, 1100, "4", block, block, block], [c.VALID, 1600, "4", block]]
        producer = [[c.LEADER, 1, "3", 4], [c.READY, 800, "3", 4], [c.FORGE, 1000, "3", 4, key]]
        clocks = dict(producer=dict(log=producer+deepcopy(validation), markers=[
            f"ccclock apply 4 {key} 1210 1400 ok",
            f"ccclock forge 4 {key} 100 900 1050"]),
            relay=dict(log=validation, markers=[f"ccclock resolve 4 {key} 1300 1650 ok"]))
        return [(4, key, 8)], clocks

    def test_block_hash_joins_and_clock_sites(self):
        import v2_clock as c
        blocks, logs = self.fixture()
        data = c.samples(blocks, logs, True)
        report = c.intervals(data, True)
        self.assertEqual(report["byReference"], dict(producer=0, relay=1))
        self.assertEqual({k:v["p99"] for k,v in report["ns"].items()},
                         dict(utcForge=200, utcFromLeader=999, utcLocalValidation=500,
                              utcRelayValidation=500, prepare=800, assemble=150, forge=950,
                              localValidation=190, relayValidation=350, forgeMinusUtc=750,
                              utcMinusRelay=150))
        with self.assertRaisesRegex(ValueError, "unexpected clock samples"):
            c.samples(blocks, logs, False)
        for column, value in ((3, 801), (10, 901), (13, "reapply"), (14, 10), (17, 120)):
            with self.subTest(column=column), self.assertRaises(ValueError):
                changed = deepcopy(data)
                changed[0][column] = value
                c.intervals(changed, True)

    def test_bad_joins_batches_and_reapplications(self):
        import v2_clock as c
        for case in range(9):
            blocks, logs = self.fixture()
            relay = logs["relay"]
            markers = relay["markers"]
            if case == 0:
                markers.clear()
            elif case == 1:
                markers += markers
            elif case == 2:
                markers[0] = markers[0].replace("a"*64, "b"*64)
            elif case == 3:
                markers[0] = markers[0].replace("resolve", "reapply")
            elif case == 4:
                markers[0] = markers[0].replace("ok", "rejected")
            elif case == 5:
                relay["log"][0][5] = "b"*64+"@5"
            elif case == 6:
                relay["log"][1][2] = "7"
            elif case == 7:
                relay["log"].append(relay["log"][0])
            else:
                logs["producer"]["log"].pop(1)
            with self.subTest(case=case), self.assertRaises(ValueError):
                c.samples(blocks, logs, True)

    def test_ns_parser_eventlog_and_tail(self):
        import v2_clock as c
        from test_gc_trial import eventlog
        self.assertEqual(c.utc_ns("2026-12-31T23:59:59.999999999Z")+1,
                         c.utc_ns("2027-01-01T00:00:00Z"))
        self.assertEqual(c.utc_ns("1970-01-01T00:00:00.000001002Z"), 1002)
        with self.assertRaises(ValueError):
            c.utc_ns("1970-01-01T00:00:00")
        self.assertEqual(c.distribution(list(range(100)))["p99"], 98)
        sample = self.fixture()[1]["relay"]["markers"][0]
        blob = eventlog([(19, 10, b"other"), (19, 11, sample.encode())])
        markers = []
        self.assertEqual(list(c.phases.events(blob, node_clocks=markers)), [])
        self.assertEqual(markers, [sample])
        with self.assertRaisesRegex(ValueError, "truncated"):
            list(c.phases.events(blob[:-1], node_clocks=[]))

    def test_original_utc_coverage(self):
        import v2_clock as c
        result = c.pilot(c.RETAINED)
        self.assertEqual([e["blocks"] for e in result["epochs"]], [325, 346, 323, 39])
        self.assertEqual(result["ns"]["utcFromLeader"]["p99"], 20030011)
        self.assertEqual(result["ns"]["utcForge"]["p99"], 2008142)

    def test_calibration_cannot_mix_clocked_and_original(self):
        import clock_analysis as analysis
        c = analysis.c
        report = c.read(c.RETAINED / "summary.json")
        series = analysis.load(c.RETAINED / "clocks.cbor.zst")
        builds = report["builds"]
        c.check_builds(builds)
        for swap in ("candidate-clocked", "stock"):
            changed = dict(builds)
            changed[swap], changed["candidate"] = changed["candidate"], changed[swap]
            with self.assertRaisesRegex(ValueError, "wrong clock experiment builds"):
                c.check_builds(changed)
        for field, value in (("binary", builds["candidate"]["binary"]), ("demandSha256", "f"*64),
                             ("fundsSha256", "f"*64), ("tip", "f"*64)):
            with patch.dict(report["runs"]["candidate-clocked"], {field:value}), self.assertRaises(ValueError):
                c.checked(report["runs"], series, builds)
        series["stock-clocked"][50][11] += 1
        with self.assertRaisesRegex(ValueError, "changed clock rows"):
            c.checked(report["runs"], series, builds)

    def test_clock_payment_alignment_and_strict_window(self):
        import clock_analysis as a
        self.assertEqual([a.window(k) for k in a.CONTROL], [2021, 2829])
        slots = (0, 5658, 5661, 14000, 19658, 19670, 28018)
        self.assertEqual(a.crossings([[s] for s in slots], 5658), [2, 5])
        self.assertEqual(a.crossings([[s] for s in slots], -1), [0, 3, 6])
        # Equal widths at different transaction positions do not denote the same batch.
        def make(widths):
            return [[i, "key", w, 0, 1, 5, 0, 0, 1, 10] for i, w in enumerate(widths)]
        cases = a.matched(make([2, 0, 1, 3, 2]), make([1, 0, 2, 3, 0, 2]))
        self.assertEqual((cases["commonNonempty"], cases["transactions"]), (2, 5))
        with self.assertRaises(ValueError):
            a.matched(make([2, 1]), make([1, 2]))

    def test_observed_clock_differences(self):
        import clock_analysis as a
        results = a.analyze()
        observed = results["comparison"]["diagnostic"]
        self.assertEqual(observed["deltaP99Ns"]["forge"], 3329877)
        self.assertEqual(observed["deltaP99Ns"]["relayValidation"], 1733433)
        self.assertEqual(observed["matching"]["commonNonempty"], 506)
        self.assertEqual(observed["matching"]["transactions"], 4536)
        for arm, run in results["arms"].items():
            self.assertEqual(run["forceAfter"], 5658)
            ranks = [v["rankFromSlowest"] for v in run["firstAfterForce"]]
            self.assertEqual(sorted(r["utcFromLeader"] for r in ranks), [1, 2, 3])
            if arm.endswith("-clocked"):
                self.assertEqual(run["forgeTail"], 11)
                self.assertGreaterEqual(run["minimumPreparationBasisPoints"], 9700)
                self.assertEqual(sorted(r["relayValidation"] for r in ranks), [1, 2, 3])

    def test_shifted_reward_window_keeps_unexplained_pause(self):
        import clock_analysis as a
        results = a.controls(a.c.RETAINED)
        for k, delays, ranks in (("500", [4075, 4067, 4060], [3, 2, 1]),
                                 ("700", [5659, 5670, 5675], [4, 3, 2])):
            force = results[k]["firstAfterForce"]
            self.assertEqual([point["offset"] for point in force], delays)
            self.assertEqual([point["rankFromSlowest"]["utcFromLeader"] for point in force], ranks)
            self.assertGreater(min(p["ns"]["utcFromLeader"] for p in force), 53_000_000)
            self.assertLess(max(p["utcFromLeader"] for p in results[k]["firstAfterComparison"]), 2_100_000)
        unexplained = results["700"]["slowestLeaderInterval"]
        self.assertEqual((unexplained["height"], unexplained["ns"]["utcFromLeader"]), (398, 137202700))


class ForecastCost(unittest.TestCase):
    def test_frozen_reference_and_single_parent_change(self):
        import forecast_cost as f
        compiled = f.sources()["Reference.hs"]
        start = compiled.index(b"distribution ::")
        end = compiled.index(b"concatOnly ::")
        reference = compiled[start:end].rstrip()
        self.assertIn(reference, f.BASE.read_bytes())
        parent = br'C.hashBytes ("\x11" <> l <> r)'
        better = br'C.hashBytes (B.concat ["\x11", l, r])'
        self.assertEqual(reference.count(parent), 1)
        self.assertEqual(compiled[end:].rstrip(), reference.replace(parent, better)
                         .replace(b"distribution", b"concatOnly"))
        with patch.object(f, "PIN", "0"*64), self.assertRaises(ValueError):
            f.sources()

    def test_every_order_on_every_distribution(self):
        import forecast_cost as f
        plan = list(f.schedule())
        self.assertEqual(len(plan), 19200)
        orders = [[] for _ in f.EPOCHS]
        for offset in range(0, len(plan), len(f.NAMES)):
            group = plan[offset:offset+len(f.NAMES)]
            index, = {i for i, _ in group}
            orders[index].append(tuple(j for _, j in group))
        for row in orders:
            self.assertEqual(sorted(row), list(permutations(range(5))))

    def test_generated_odd_tails_and_sentinel(self):
        import forecast_cost as f
        cases = {}
        for raw, expected in f.generated():
            pools, denominator = f.cbor2.loads(raw)
            amounts = [n for _, n, _ in pools.values()]
            self.assertEqual(denominator, max(1, sum(amounts)))
            cases[len(pools)] = sum(amounts), expected
        self.assertEqual(len(cases), 146)
        self.assertEqual([cases[n][0] for n in (0, 1, 19)], [0, 1, 0])
        self.assertNotEqual(cases[0][1], cases[19][1])
        self.assertTrue({4095, 4096, 4097}.issubset(cases))

    def test_reject_bad_measurements(self):
        import forecast_cost as f
        roots = [bytes(32)]
        plan = [(0, arm) for arm in range(5)]
        rows = [[0, arm, 500-arm, 1000, int(arm == 4), 0, int(arm == 4)*100, roots[0]]
                for _, arm in plan]

        def summary(data):
            return f.summarize(b"".join(f.RECORD.pack(*r) for r in data), roots, plan)
        correct = summary(rows)
        self.assertEqual(correct["packed"]["epochMedianDeltaNs"], [-4])
        self.assertIsNone(correct["packed"]["noCollectionNs"])
        self.assertEqual(correct["carry"]["noCollectionNs"]["p99"], 498)
        for i, val in enumerate([1, 2, 0, 0, 0, 1, 1, b"x"*32]):
            altered = deepcopy(rows)
            altered[4 if i == 4 else 0][i] = val
            with self.subTest(i=i), self.assertRaises(ValueError):
                summary(altered)
        for changed in (rows[:-1], rows + [rows[0]], rows[::-1]):
            with self.assertRaises(ValueError):
                summary(changed)

    def test_comparison_exposes_order_effect(self):
        import forecast_cost as f
        # Five equal methods on a simulated host where later calls are slower.
        def row(arm, pos, index=0):
            return f.RECORD.pack(index, arm, 100 + pos, 1, 0, 0, 0, bytes(32))
        raw = b"".join(row(arm, pos) for order in f.ORDERS for pos, arm in enumerate(order))
        for record in f.comparisons(raw).values():
            self.assertEqual((record["pairs"], record["faster"]), (120, 60))
            self.assertLess(record["earlierMedianNs"], 0)
            self.assertGreater(record["laterMedianNs"], 0)
            self.assertEqual(record["pairedMedianNs"], 0)
            self.assertEqual(record["positionMedianDeltaNs"], [0]*5)
        for invalid in (raw[:-f.RECORD.size], raw[f.RECORD.size*5:], row(0, 0, 1)+raw[f.RECORD.size:]):
            with self.assertRaises(ValueError):
                f.comparisons(invalid)

    def test_rotation_changes_only_interleaving(self):
        import forecast_cost as f
        def series(rotated):
            rounds = [[] for _ in f.EPOCHS]
            last = {}
            raw = bytearray()
            for t, (i, arm) in enumerate(f.schedule(rotated)):
                if rotated and i in last:
                    self.assertGreaterEqual(t-last[i], len(f.EPOCHS)-1)
                last[i] = t
                rounds[i].append(arm)
                raw.extend(f.RECORD.pack(i, arm, 90+arm+i, 200, 1, 0, 17, bytes(32)))
            return rounds, raw
        same, a = series(False)
        rotated, b = series(True)
        self.assertEqual(same, rotated)
        self.assertNotEqual(a, b)
        self.assertEqual(f.comparisons(a), f.comparisons(b))
        with self.assertRaises(ValueError):
            f.summarize(b, [bytes(32)]*len(f.EPOCHS))

    def test_forecast_observations(self):
        import forecast_cost as f
        from contextlib import redirect_stdout
        import io
        _, roots, metadata = f.corpus()
        with redirect_stdout(io.StringIO()):
            report = f.check(f.OUT, roots, metadata)
        self.assertEqual(report["inputs"]["measurements"], 19200)
        self.assertEqual(report["results"]["reference"]["ns"]["median"], 1337618)
        self.assertEqual(report["results"]["packed"]["allocatedBytes"]["median"], 3120192)
        raw = f.zstandard.ZstdDecompressor().decompress((f.OUT/"timings.bin.zst").read_bytes())
        delta = f.comparisons(raw)["carry minus reference"]
        self.assertEqual(delta["pairedMedianNs"], -90962.5)
        self.assertEqual(delta["positionMedianDeltaNs"][0], 18207)
        self.assertTrue(all(x < 0 for x in delta["positionMedianDeltaNs"][1:]))

    def test_forecast_controls(self):
        import forecast_cost as f
        from contextlib import redirect_stdout
        import io
        with redirect_stdout(io.StringIO()):
            reports = f.controls(f.OUT/"controls")
        self.assertEqual(len(reports), 4)
        for name, report in reports.items():
            r = report["results"]
            self.assertEqual(r["concatOnly"]["fasterMaps"], 0)
            self.assertEqual(r["carry"]["fasterMaps"], 32)
            self.assertEqual(r["packed"]["fasterMaps"], 32)
            self.assertEqual(r["packed"]["allocatedBytes"]["median"], 3120192)
            self.assertEqual(r["reference"]["callsWithGc"] == 3840, name.endswith("-4"))
            self.assertEqual(report["inputs"]["measurements"], 19200)
        self.assertNotEqual(reports["same-4"]["inputs"], reports["rotate-4"]["inputs"])
        self.assertEqual(reports["rotate-32"]["inputs"], reports["rotate-4"]["inputs"])


class StreamingInterop(unittest.TestCase):
    def test_mixed_activations_and_controls(self):
        import forecast_trial as t
        r = t.report(t.OUT, retained=True)
        self.assertEqual([v["blocks"] for v in r["transitions"].values()], [362, 364])
        self.assertEqual([v["accepted"] for v in r["faults"].values()], [0, 130, 112])
        for v in r["transitions"].values():
            self.assertEqual([e["fields"] for e in v["epochs"]], [10, 11, 11, 11])
            self.assertEqual(v["legacyBlocks"], v["epochs"][0]["blocks"])
        for k in ("stream", "stream.inputs", "stream.plan.json", "binary"):
            with patch.dict(r["tools"], {k:"0"*64}), self.assertRaises(ValueError):
                t.check_tools(r["tools"])

    def test_reject_wrong_roles_counts_and_boundary_reports(self):
        import forecast_trial as t
        r = t.read(t.OUT/"summary.json")
        t.workload(r["load"], r["tools"])
        for changes in ({"relay":r["tools"]["stream"]}, {"transactions":0}, {"firstStakeChange":1},
                        {"fundsSha256":"0"*64}, {"tip":r["load"]["honest"]["tip"]},
                        {"boundaryProofs":r["load"]["honest"]["boundaryProofs"]}):
            with patch.dict(r["load"]["stream"], changes), self.assertRaises(ValueError):
                t.workload(r["load"], r["tools"])


class FixedInputs(unittest.TestCase):
    def test_frozen_networks_and_slot_order(self):
        import fixed_inputs as f
        for name in (*f.SMALL, f.FULL, f.STOCK):
            record = f.unpack(name)
            points, info = f.identify(name, record)
            self.assertEqual(points[-1][1], info["tip"])
            self.assertEqual(len(record["snapshots"][3]["pools"]), 2875)
            self.assertEqual(sum(p[0] < 14000 for p in points),
                             f.metadata(name)["perEpoch"][0]["blocks"])
            with patch.dict(record, chain=record["chain"][1:]), self.assertRaisesRegex(ValueError, "broken input"):
                f.identify(name, record)

    def test_common_genesis_except_for_byron(self):
        import fixed_inputs as f
        name = f.SMALL[0]
        record = f.unpack(name)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/"restored"
            f.prepare(name, record, folder)
            actual = f.read(folder/"config.json")
            saved = record["settings"]
            self.assertEqual({k for k in actual if actual[k] != saved[k]}, {"ByronGenesisHash", "TraceOptions"})
            self.assertEqual(actual["ShelleyGenesisHash"], record["genesis"])
            with patch.dict(saved, AlonzoGenesisHash="0"*64), self.assertRaisesRegex(ValueError, "Alonzo"):
                f.prepare(name, record, Path(tmp)/"other")


class FixedReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import fixed_replay as f
        c = f.inputs
        cls.points, cls.expected = c.identify(c.STOCK, c.unpack(c.STOCK))
        raw = f.zstandard.ZstdDecompressor().decompress((c.OUT/"stock.cbor.zst").read_bytes())
        cls.fresh, cls.reopen = f.cbor2.loads(raw)

    def test_configuration_must_reproduce(self):
        import fixed_replay as f
        name = f.TARGETS[0]
        _, info = f.inputs.identify(name, f.inputs.unpack(name))
        case = dict(name=name, input=info, config=dict.fromkeys(
            ["config.json", *[k+"-genesis.json" for k in f.inputs.GENESIS]], "0"*64))
        with self.assertRaisesRegex(ValueError, "different genesis or configuration"):
            f.checked_network(case, {}, name)

    def test_control_with_real_push_and_snapshot_events(self):
        import fixed_replay as f
        cold, warm = f.stock_control()
        self.assertEqual((cold["count"], cold["selectionNs"]), (1033,5732420376))
        self.assertEqual((warm["count"], warm["selectionNs"]), (700,3036047403))
        for name in f.TARGETS:
            runs = list(f.schedule(name))
            self.assertEqual(f.Counter(k for _,k,reopen in runs if not reopen), dict.fromkeys(f.ORDER, 2))
            self.assertEqual([(k,r) for _,k,r in runs if r],
                             [("stream","honest"), ("honest","stream")] if name == "full" else [])

    def test_control_rejects_wrong_branch_and_unmatched_snapshot(self):
        import fixed_replay as f
        def check(row):
            return f.summary(row,self.points,self.expected,333,False,stock=True)
        with patch.dict(self.reopen["incoming"], {"slot":self.points[0][0]}), self.assertRaises(ValueError):
            check(self.reopen)
        for key in ("startingBlock","currentBlock","targetBlock"):
            changed = deepcopy(self.reopen)
            first = next(d for _,_,d in changed["events"] if d["kind"] == f.clock.PUSH)
            first[key] = f.point(self.points[0])
            with self.assertRaisesRegex(ValueError, "wrong ledger push"):
                check(changed)
        altered = deepcopy(self.reopen)
        altered["events"] = [e for e in altered["events"] if e[2]["kind"] != "ReplayFromSnapshot"]
        with self.assertRaisesRegex(ValueError, "failed handoff"):
            check(altered)

    def test_incomplete_stock_shutdown_is_unusable(self):
        import fixed_replay as f
        path = f.inputs.OUT/"stock-incomplete.cbor.zst"
        row = f.cbor2.loads(f.zstandard.ZstdDecompressor().decompress(path.read_bytes()))
        self.assertEqual([d["kind"] for _,_,d in row["events"][-2:]], ["ShutdownRequested","DBClosed"])
        self.assertEqual(sum(d["kind"] == f.clock.PUSH for _,_,d in row["events"]), 700)
        with self.assertRaisesRegex(ValueError, "incomplete shutdown"):
            f.summary(row,self.points,self.expected,333,False)
        path = f.inputs.OUT/"stock-retry.cbor.zst"
        retry = f.cbor2.loads(f.zstandard.ZstdDecompressor().decompress(path.read_bytes()))
        self.assertEqual(retry["incoming"], row["incoming"])
        self.assertTrue(f.summary(retry,self.points,self.expected,333,False)["closedEvent"])

    def test_marker_identity_order_and_validation_mode(self):
        import fixed_replay as f
        # Synthetic monotonic readings over the known control trace for parser tests.
        row = self.fresh | dict(readyNs=1, tipNs=2, beforeExit=self.fresh["tip"],
                                clean=[False,False,True], exitCode=0, markers=[
            f"ccclock resolve {s} {k} {i*5+1} {i*5+3} ok" for i,(s,k,_) in enumerate(self.points)])
        def check(data):
            return f.summary(data,self.points,self.expected,0,True)
        result = check(row)
        self.assertEqual(result["sumNs"], 2066)
        self.assertEqual(len(result["tail"]), 11)
        self.assertEqual([p["height"] for p in result["firstAfterForce"]], [128,456,741,932])
        self.assertEqual(result["tail"][-1]["durationNs"], result["validationNs"]["p99"])
        for change in (dict(exitCode=1),dict(clean=[False,False,False]),dict(beforeExit={})):
            with self.assertRaisesRegex(ValueError,"incomplete shutdown"):
                check(row | change)
        open_trace = [e for e in row["events"] if e[2]["kind"] != "TraceOpenEvent.ClosedDB"]
        self.assertFalse(check(row | dict(events=open_trace))["closedEvent"])
        with self.assertRaisesRegex(ValueError,"incomplete shutdown"):
            check(row | dict(events=open_trace, exitCode=1))
        with self.assertRaisesRegex(ValueError,"wrong closed tip"):
            check(row | dict(events=open_trace+[[0,"1",dict(kind="TraceOpenEvent.ClosedDB",tip={})]]))
        # RTS capability buffers may be flushed out of order.
        self.assertEqual(check(row | dict(markers=row["markers"][::-1])), check(row))
        rest = row["markers"][1:]
        first = row["markers"][0]
        for replacement in ([], [first]*2, [first.replace("resolve","reapply")],
                            [first.replace(" 1 3 "," 1 9 ")], [first.replace("ok","rejected")],
                            [first.replace(self.points[0][1],"f"*64)]):
            with self.assertRaises(ValueError):
                check(row | dict(markers=replacement+rest))

    def test_opposite_order_preserves_difference_and_rejects_shorter_suffix(self):
        import fixed_analysis as a
        cold, warm = a.replay.stock_control()
        run = dict(cold, index=0, fromSnapshot=None, exe=a.replay.METER,
                   validationNs=dict(p50=42,p99=62,maximum=82), sumNs=3000,
                   boundaries=[dict(height=44,slot=14002,transactions=3,durationNs=73)],
                   firstAfterForce=[dict(height=3,slot=5660,transactions=2,durationNs=82)])
        other = run | dict(index=1, exe=a.replay.ALT, validationNs=dict(p50=41,p99=57,maximum=84),
                           boundaries=[run["boundaries"][0] | dict(durationNs=71)])
        for x,y in ((run,other),(other,run)):
            row = a.difference(x | dict(index=0), y | dict(index=1), True)
            self.assertEqual((row["p99Ns"],row["boundaries"]), (-5,[-2]))
        with self.assertRaisesRegex(ValueError, "not a cold"):
            a.difference(run, other | warm, True)
        with patch.dict(other["boundaries"][0], slot=14011), self.assertRaisesRegex(ValueError,"misaligned"):
            a.difference(run, other, True)
