"""Render the review figures deterministically from the published records."""

import argparse
from html import escape
import json
from math import ceil, floor
from statistics import median
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "results/figures"
MANIFEST = json.loads((ROOT / "review/manifest.json").read_bytes())
INK, MUTED, GUIDE = "#171717", "#474747", "#939393"
SERIF = "Times New Roman, Liberation Serif, Times, serif"


def record(name):
    return json.loads((ROOT / MANIFEST["evidence"][name]["artifact"]).read_bytes())


class Figure:
    def __init__(self, height, title, description):
        self.items = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 {height}" width="1200" height="{height}" role="img" aria-labelledby="title desc">',
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(description)}</desc>',
            '<g font-family="Arial, Helvetica, sans-serif" style="font-variant-numeric:tabular-nums">',
        ]
        self.items.append('<rect width="100%" height="100%" fill="white"/>')
        self.label(36, 46, title, 34, bold=True, serif=True)

    def label(
        self,
        x,
        y,
        value,
        size=18,
        color=INK,
        bold=False,
        align="start",
        *,
        serif=False,
        italic=False,
    ):
        attrs = f'font-family="{SERIF}" ' if serif else ""
        if bold:
            attrs += 'font-weight="bold" '
        if italic:
            attrs += 'font-style="italic" '
        self.items.append(
            f'<text x="{x:g}" y="{y:g}" font-size="{size}" {attrs}text-anchor="{align}" fill="{color}">{escape(str(value))}</text>'
        )

    def line(self, x1, y1, x2, y2, color=INK, width=1.5, *, dashed=False):
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        self.items.append(
            f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{color}" stroke-width="{width}"{dash}/>'
        )

    def marker(self, x, y, missed):
        if missed:
            self.items.append(
                f'<rect x="{x - 5.5:g}" y="{y - 5.5:g}" width="11" height="11" fill="{INK}"/>'
            )
        else:
            self.items.append(
                f'<circle cx="{x:g}" cy="{y:g}" r="5.5" fill="white" stroke="{INK}" stroke-width="2.2"/>'
            )

    def finish(self):
        return "\n".join([*self.items, "</g>", "</svg>", ""])


def panel(svg, x, y, title, note, series, limit, unit, lo, hi, ticks):
    svg.label(x, y, title, 26, bold=True, serif=True)
    svg.label(x + 540, y, f"Limit +{limit}{unit}", 21, align="end", serif=True, italic=True)
    svg.label(x, y + 27, note, 18, MUTED)

    def axis(value):
        return x + 83 + 361 * (value - lo) / (hi - lo)

    top, height = y + 72, 250
    svg.line(axis(lo), top, axis(hi), top, MUTED)
    for tick in ticks:
        pos = axis(tick)
        svg.line(pos, top - 5, pos, top, MUTED)
        svg.label(pos, top - 11, f"{tick:g}".replace("-", "−"), 17, MUTED, align="middle")
    svg.line(axis(0), top, axis(0), top + height, GUIDE)
    svg.line(axis(limit), top, axis(limit), top + height, dashed=True, width=2)
    misses = 0
    for i, (name, value) in enumerate(series):
        if not lo < value < hi:
            raise ValueError("measurement outside plot range")
        missed = value >= limit
        misses += missed
        cy = top + (i + 0.5) * height / len(series)
        pos = axis(value)
        svg.label(x, cy + 6, name, 18, MUTED)
        svg.line(axis(0), cy, pos, cy, MUTED)
        svg.marker(pos, cy, missed)
        svg.label(
            x + 540, cy + 6, f"{value:+.3f}".replace("-", "−"), 18, bold=missed, align="end"
        )
    svg.label(
        x,
        top + height + 25,
        f"{misses} of {len(series)} observations at or above the limit",
        20,
        serif=True,
        italic=True,
    )


def performance():
    svg = Figure(
        963,
        "Paired changes in node performance",
        "Each row compares an enabled run with its designated control. Squares mark missed limits.",
    )
    svg.label(36, 79, "Enabled run relative to its control", 19, MUTED)
    svg.marker(430, 73, False)
    svg.label(448, 79, "Below limit", 19)
    svg.marker(642, 73, True)
    svg.label(660, 79, "At or above limit", 19)
    svg.line(910, 73, 956, 73, width=2, dashed=True)
    svg.label(970, 79, "Proposed limit", 19)
    svg.line(36, 99, 1164, 99)
    limits = MANIFEST["acceptance"]
    links = record("receivers")["links"]
    sync = [
        (f"{place} {i + 1}", pair["combined"])
        for link, place in [("near", "UK"), ("far", "JP")]
        for i, pair in enumerate(links[link]["8194"]["paired"])
    ]
    scheduled = record("scheduled")["paired"]

    def timings(key):
        return [(f"Pair {i + 1}", row["compact"][key] / 1e6) for i, row in enumerate(scheduled)]

    rss = [
        (f"Pair {i + 1}", r["delta"]["peakRssPercent"])
        for i, r in enumerate(record("replay")["runs"])
    ]
    panel(
        svg,
        36,
        136,
        "(a)  Synchronization time (%)",
        "encoding-new, 8,194 blocks per receiver",
        sync,
        limits["extraSyncPercentBelow"],
        "%",
        -8,
        17,
        (-5, 0, 5, 10, 15),
    )
    panel(
        svg,
        624,
        136,
        "(b)  Forging p99 (ms)",
        "validate-compact, scheduled private payments",
        timings("forgeNs"),
        limits["extraForgeP99MsBelow"],
        " ms",
        -0.08,
        1.2,
        (0, 0.25, 0.5, 0.75, 1),
    )
    panel(
        svg,
        36,
        534,
        "(c)  Validation p99 (ms)",
        "validate-compact, scheduled private payments",
        timings("validationNs"),
        limits["extraValidationP99MsBelow"],
        " ms",
        -0.52,
        1.4,
        (-0.5, 0, 0.5, 1),
    )
    panel(
        svg,
        624,
        534,
        "(d)  Peak resident memory (%)",
        "cloud-encoder, mainnet epochs 640–669",
        rss,
        limits["extraPeakRssPercentBelow"],
        "%",
        -6.2,
        5.6,
        (-6, -4, -2, 0, 2, 4),
    )
    svg.line(36, 904, 1164, 904)
    svg.label(
        36,
        938,
        "Four rounds in Japan and the eighth mainnet pair are missing. These results do not establish production bounds.",
        18,
        MUTED,
    )
    return svg.finish()


def coverage():
    limits = MANIFEST["acceptance"]

    def measured(metric, maximum):
        return "Miss" if maximum >= limits[metric] else "Sample"

    def sync(v):
        return measured("extraSyncPercentBelow", v)

    def forge(v):
        return measured("extraForgeP99MsBelow", v)

    def validation(v):
        return measured("extraValidationP99MsBelow", v)

    def memory(v):
        return measured("extraPeakRssPercentBelow", v)

    scheduled = [r["compact"] for r in record("scheduled")["paired"]]
    sites = [site for pair in record("live")["pairs"] for site in pair["sites"].values()]
    arrivals = record("arrivals")["candidate"]
    receivers = record("receivers")["links"].values()
    replay = [r["delta"] for r in record("replay")["runs"]]
    gc = record("collector")
    if gc["complete"]:
        raise ValueError("update the partial trial label for new data")
    changes = [r for link in receivers for r in link["timing"]["rounds"]]

    def relative(r, key):
        return 100 * (r["on"][key] / r["off"][key] - 1)

    cold = record("integrated")["comparisons"]["enabledVsUpstream"]

    def production(name):
        data = record(name)["comparisons"]["enabledVsUpstream"]
        return [
            None,
            None,
            forge(data["forgeP99Us"]["maximum"]),
            validation(max(data[role + "ValidationP99Us"]["maximum"] for role in ("relay", "edge"))),
            memory(max(data[role + "PeakRss"]["maximum"] for role in ("producer", "relay", "edge"))),
        ]

    table = [
        ("recovery", "Stake-changing forks", ["Checked", None, None, None, None]),
        (
            "scheduled",
            "Scheduled blocks",
            [
                None,
                None,
                forge(max(r["forgeNs"] for r in scheduled) / 1e6),
                validation(max(r["validationNs"] for r in scheduled) / 1e6),
                memory(max(r["peakRss"] for r in scheduled)),
            ],
        ),
        (
            "live",
            "Live network · 1 pair",
            [
                None,
                None,
                forge(max(s["forgeP99DeltaUs"] for s in sites) / 1000),
                validation(
                    max(v for s in sites for v in s["validationP99DeltaUs"].values()) / 1000
                ),
                memory(max(v for s in sites for v in s["peakRssPercent"].values())),
            ],
        ),
        (
            "arrivals",
            "Fixed fork arrivals",
            [
                None,
                None,
                None,
                validation(arrivals["firstP99Ns"]["delta"]["max"] / 1e6),
                memory(arrivals["peakRssBytes"]["percent"]["max"]),
            ],
        ),
        (
            "receivers",
            "UK and Japan · 8/12",
            [
                None,
                sync(max(relative(r, "elapsedUs") for r in changes)),
                None,
                validation(
                    max(r["on"]["ledgerP99Us"] - r["off"]["ledgerP99Us"] for r in changes) / 1000
                ),
                memory(max(relative(r, "peakRssBytes") for r in changes)),
            ],
        ),
        (
            "replay",
            "30 epochs · 7/8 pairs",
            [
                None,
                None,
                None,
                validation(max(r["validationP99DeltaMs"] for r in replay)),
                memory(max(r["peakRssPercent"] for r in replay)),
            ],
        ),
        ("collector", "Epoch 667 · 1/6 rounds", [None, None, None, "Partial", "Partial"]),
        (
            "integrated",
            "Cold sync · 6 rounds",
            [
                None,
                sync(cold["syncUs"]["maximum"]),
                None,
                validation(cold["validationP99Us"]["maximum"]),
                memory(cold["peakRss"]["maximum"]),
            ],
        ),
        ("integrated-live", "Live VM · 6 rounds", production("integrated-live")),
        ("integrated-recovery", "Stake-changing forks", ["Checked", None, None, None, None]),
        (
            "forging",
            "Cold forge · 18 layouts",
            [
                None,
                None,
                forge(record("forging")["cases"]["cold"]["comparisons"]["enabledVsUpstream"]["p99Ms"]["maximum"]),
                None,
                None,
            ],
        ),
        ("primed", "Live VM · 6 rounds", production("primed")),
        ("primed-restore", "Snapshot · 4 pairs", ["Checked", None, None, None, None]),
        ("primed-recovery", "Stake-changing forks", ["Checked", None, None, None, None]),
        (
            "relay",
            "Matched relay · 24 layouts",
            [None, None, None, validation(record("relay")["comparisons"]["enabledVsUpstream"]["passes"]["maximum"] / 1e6), None],
        ),
        (None, "Required production trial", ["Open"] * 5),
    ]
    bottom = 166 + len(table) * 40
    svg = Figure(
        bottom + 114,
        "Experimental coverage by implementation",
        "Outcomes for each build and workload. Blank cells fall outside the selected comparison.",
    )
    svg.label(
        36,
        80,
        "Each row describes one workload. Blank cells indicate measures outside that comparison.",
        19,
        MUTED,
    )
    svg.line(36, 104, 1164, 104, width=2.5)
    svg.label(36, 138, "Build profile", 21, bold=True, serif=True)
    svg.label(245, 138, "Workload", 21, bold=True, serif=True)
    for j, heading in enumerate(["Recovery", "Sync", "Forge p99", "Validate p99", "Peak RSS"]):
        svg.label(564 + 134 * j, 138, heading, 21, bold=True, align="middle", serif=True)
    svg.line(36, 154, 1164, 154)
    for i, (key, title, values) in enumerate(table):
        y = 186 + i * 40
        if not key:
            svg.line(36, y - 24, 1164, y - 24)
        profile = MANIFEST["evidence"][key]["profiles"][0] if key else "One candidate"
        svg.label(36, y, profile, 19)
        svg.label(245, y, title, 19)
        for j, status in enumerate(values):
            if status:
                svg.label(
                    564 + 134 * j,
                    y,
                    status,
                    19,
                    bold=status == "Miss",
                    align="middle",
                    italic=status in ("Partial", "Open"),
                )
    svg.line(36, bottom, 1164, bottom, width=2.5)
    svg.label(
        36,
        bottom + 33,
        "Checked indicates observed recovery. Sample means all measured pairs were below the proposed limit.",
        18,
        MUTED,
    )
    svg.label(
        36,
        bottom + 62,
        "Miss indicates at least one pair at or above the limit. Partial marks an incomplete diagnostic trial.",
        18,
        MUTED,
    )
    svg.label(
        36,
        bottom + 91,
        "Open marks the evidence still required at production scale. No sample establishes a deployment bound.",
        18,
        MUTED,
    )
    return svg.finish()


def relay():
    data = record("relay")
    left, right = [
        data["comparisons"][key]["differencesNs"]
        for key in ("enabledVsUpstream", "repeatVsUpstream")
    ]
    values = [v / 1e6 for series in (left, right) for row in series for v in row]
    step = next(n for n in (0.5, 1, 2, 4, 5, 10, 20, 50, 100) if (max(values) - min(values)) / n <= 7)
    lo = floor(min(*values, 0) / step)
    hi = ceil(max(*values, 1) / step)
    bottom = 190 + 26 * len(left)
    svg = Figure(
        bottom + 106,
        "Change in relay validation p99 on matched blocks",
        "Paired differences in milliseconds for the revised build and an identical repeated upstream build.",
    )
    svg.label(36, 80, "Each row uses the same payments and slots. A line spans four paired differences. Its marker shows their median.", 19, MUTED)
    svg.label(36, 132, "Layout", 23, bold=True, serif=True)
    for i, name in enumerate(data["order"]):
        round_id, arm = name.split("-")
        y = 200 + 26 * i
        if i % 4 == 0:
            svg.line(36, y - 14, 1164, y - 14, GUIDE, 1)
        svg.label(36, y + 6, f"{int(round_id) + 1}   {arm}", 17)
    for x, title, pairs in (
        (208, "Enabled minus upstream (ms)", left),
        (709, "Upstream repeat minus upstream (ms)", right),
    ):
        svg.label(x + 224, 132, title, 23, bold=True, align="middle", serif=True)

        def axis(ms):
            return x + 448 * (ms / step - lo + 0.25) / (hi - lo + 0.5)

        for tick in range(lo, hi + 1):
            val = tick * step
            pos = axis(val)
            svg.label(pos, 167, f"{val:g}".replace("-", "−"), 17, MUTED, align="middle")
            svg.line(pos, 179, pos, 186, MUTED)
        svg.line(axis(0), 186, axis(0), bottom, GUIDE, 1)
        svg.line(axis(1), 186, axis(1), bottom, dashed=True)
        for i, row in enumerate(pairs):
            y = 200 + 26 * i
            svg.line(axis(min(row) / 1e6), y, axis(max(row) / 1e6), y, MUTED, 2)
            mid = median(row) / 1e6
            svg.marker(axis(mid), y, mid >= 1)
    svg.line(36, bottom, 1164, bottom, width=2)
    svg.label(36, bottom + 36, "The dashed line marks +1 ms. Squares indicate medians at or above that limit. Negative values mean faster validation.", 18, MUTED)
    svg.label(36, bottom + 68, "Layout labels identify the original live round and payment schedule. Each replay ran on the same Linux guest.", 18, MUTED)
    return svg.finish()


def sites():
    data = record("site-latency")
    svg = Figure(
        490,
        "Relative validation time on the two relays",
        "India validation time divided by Latvia validation time on the same block. "
        "The ratio falls near the private network’s rollback limit in both runs.",
    )
    svg.label(36, 81, "India time divided by Latvia time on the same block. Each point is the median for up to 50 blocks.", 20, MUTED)
    svg.line(90, 408, 1148, 408)
    svg.line(90, 138, 90, 408)

    def x(height):
        return 90 + height * 1058 / data["windows"][0]["enabled"]["blocks"]

    def y(ratio):
        return 408 - 90 * ratio

    for tick in (0, 0.5, 1, 1.5, 2, 2.5, 3):
        svg.label(78, y(tick) + 6, f"{tick:g}×", 18, MUTED, align="end")
        svg.line(85, y(tick), 90, y(tick))
    svg.line(90, y(1), 1148, y(1), GUIDE, 1.2, dashed=True)
    for tick in range(0, 1001, 100):
        svg.line(x(tick), 408, x(tick), 414)
        svg.label(x(tick), 435, tick, 18, MUTED, align="middle")
    svg.label(618, 472, "Block height", 21, align="middle", serif=True)
    for height, name in (
        (data["securityParam"], "Rollback limit"),
        (data["plannedStop"], "Planned stop"),
    ):
        svg.line(x(height), 138, x(height), 408, GUIDE, 1.2)
        svg.label(x(height), 125, name, 18, align="middle", serif=True, italic=True)
    for key, label, pos, solid in (
        ("enabled", "Enabled", 95, True),
        ("upstream", "Upstream", 254, False),
    ):
        svg.line(pos, 118, pos + 50, 118, width=2, dashed=not solid)
        svg.marker(pos + 25, 118, solid)
        svg.label(pos + 60, 125, label, 19)
        points = []
        for row in data[key]["ratioByHeight"]:
            if not 0 < row["median"] < 3:
                raise ValueError("relay ratio outside plot range")
            points.append((x(row["start"] + (row["blocks"] - 1) / 2), y(row["median"])))
        for a, b in zip(points, points[1:]):
            svg.line(*a, *b, width=2, dashed=not solid)
        for px, py in points:
            svg.marker(px, py, solid)
    return svg.finish()


def figures():
    return {
        "performance.svg": performance(),
        "coverage.svg": coverage(),
        "relay.svg": relay(),
        "sites.svg": sites(),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    for name, content in figures().items():
        path = OUTPUT / name
        if args.check:
            if path.read_bytes() != content.encode():
                raise ValueError(f"stale figure {name}")
        else:
            OUTPUT.mkdir(exist_ok=True, parents=True)
            path.write_text(content)
