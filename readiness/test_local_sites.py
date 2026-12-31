"""Guard the single-guest full-size workload against changes of route or node."""

import unittest

from candidate_network import DATA
from cluster import read
from local_sites import check_links, match_integrated
from long_sync import read_cbor


class LocalSites(unittest.TestCase):
    def test_links_must_carry_traffic_on_the_assigned_proxy(self):
        routes = {
            "relay": dict(targetRttMs=90.84, oneWayJitterMs=0.17, cpus=[6]),
            "edge": dict(targetRttMs=209.39, oneWayJitterMs=2.53, cpus=[7]),
        }
        for record in routes.values():
            record.update(mbps=100, writes=3, bytes=4096)
        check_links(routes)
        with self.assertRaisesRegex(ValueError, "missing simulated route"):
            check_links({"relay": routes["relay"]})
        for change in (
            dict(cpus=[6]),
            dict(bytes=0),
            dict(writes=0),
            dict(mbps=1),
            dict(targetRttMs=90.84),
            dict(oneWayJitterMs=0.17),
        ):
            with self.assertRaisesRegex(ValueError, "incorrect or unused"):
                check_links(dict(routes, edge=routes["edge"] | change))

    def test_match_both_node_plans_and_binaries(self):
        folder = DATA / "integrated"
        host = read(folder / "sync/host.json")
        plans = read_cbor(folder / "sync", "components")
        match_integrated(folder, host, plans)
        with self.assertRaisesRegex(ValueError, "changed component plan"):
            match_integrated(folder, host, dict(plans, shared=[]))
        for key in ("cpu", "memKiB", "kernel", "python", "binaries", "versions", "cli"):
            with self.assertRaisesRegex(ValueError, "changed test environment"):
                match_integrated(folder, host | {key: None}, plans)
