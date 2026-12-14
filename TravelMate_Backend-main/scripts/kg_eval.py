"""
Measure the quality of a city's knowledge graph.

1. Export a sample of facts to label by hand (stratified by source, so the
   smaller sources are represented too):

     venv/bin/python scripts/kg_eval.py sample Delhi --n 60 --out delhi_sample.csv

2. Open the CSV, and in the "correct" column write 1 (the fact is true) or 0 (false).
   Leave it empty to skip a row. The "evidence" column shows the quote, if any.

3. Score it:

     venv/bin/python scripts/kg_eval.py score delhi_sample.csv

   This prints precision (share of correct facts) per source, for LLM facts with
   and without a verified quote, and per confidence band. If the confidence
   numbers are meaningful, precision should rise with confidence (calibration).

Also:  venv/bin/python scripts/kg_eval.py report Delhi   (the stored build report)
"""
import argparse
import csv
import json
import os
import random
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from kg.store import get_kg_store  # noqa: E402

FIELDS = ["subject", "relation", "object", "sources", "confidence", "evidence", "correct"]
BANDS = [(0.0, 0.5), (0.5, 0.8), (0.8, 0.95), (0.95, 1.01)]


def primary_source(sources):
    """The strongest source of a fact, used to group facts for sampling and scoring."""
    for s in ("wikidata", "gemini_evidence", "wikidata_unreferenced", "gemini", "google"):
        if s in sources:
            return s
    return sources[0] if sources else "unknown"


def cmd_sample(args):
    G = get_kg_store().load_city(args.city)
    if G is None:
        sys.exit(f"No knowledge graph for {args.city}. Build it first (POST /api/kg/build).")
    groups = defaultdict(list)
    for u, v, d in G.edges(data=True):
        if d["sources"] == ["google"]:
            continue  # "place X is in city Y" from Google: not interesting to label
        groups[primary_source(d["sources"])].append((u, v, d))
    rng = random.Random(args.seed)
    per_group = max(1, args.n // max(1, len(groups)))
    rows = []
    for source, edges in sorted(groups.items()):
        for u, v, d in rng.sample(edges, min(per_group, len(edges))):
            rows.append({
                "subject": G.nodes[u].get("name", u), "relation": d["relation"],
                "object": G.nodes[v].get("name", v), "sources": "+".join(d["sources"]),
                "confidence": d.get("confidence"), "evidence": " | ".join(d.get("evidence", [])),
                "correct": "",
            })
    rng.shuffle(rows)  # so the labeller doesn't see the facts grouped by source
    with open(args.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} facts to {args.out} ({per_group} per source: {', '.join(sorted(groups))}).")
    print("Fill the 'correct' column with 1 or 0, then run: kg_eval.py score", args.out)


def _precision(rows):
    if not rows:
        return "   -  "
    correct = sum(r["correct"] for r in rows)
    return f"{correct / len(rows):6.1%} ({correct}/{len(rows)})"


def cmd_score(args):
    rows = []
    with open(args.csv) as f:
        for r in csv.DictReader(f):
            if r["correct"].strip() in ("0", "1"):
                rows.append({**r, "correct": int(r["correct"]), "confidence": float(r["confidence"]),
                             "sources": r["sources"].split("+")})
    if not rows:
        sys.exit("No labelled rows (put 1 or 0 in the 'correct' column).")
    print(f"Labelled facts: {len(rows)}   overall precision: {_precision(rows)}\n")

    print("By strongest source:")
    by_source = defaultdict(list)
    for r in rows:
        by_source[primary_source(r["sources"])].append(r)
    for source, rs in sorted(by_source.items()):
        print(f"  {source:24s} {_precision(rs)}")

    print("\nCorroborated (2+ independent providers) vs single provider:")
    multi = [r for r in rows if len({s.split('_')[0] for s in r["sources"]}) >= 2]
    single = [r for r in rows if r not in multi]
    print(f"  corroborated             {_precision(multi)}")
    print(f"  single                   {_precision(single)}")

    print("\nBy confidence band (should rise from top to bottom if calibrated):")
    for lo, hi in BANDS:
        band = [r for r in rows if lo <= r["confidence"] < hi]
        mean = sum(r["confidence"] for r in band) / len(band) if band else 0
        print(f"  {lo:.2f}-{min(hi, 1):.2f}  mean conf {mean:.2f}   precision {_precision(band)}")


def cmd_report(args):
    report = get_kg_store().city_report(args.city)
    if not report:
        sys.exit(f"No knowledge graph for {args.city}.")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("sample", help="export facts to label")
    p.add_argument("city")
    p.add_argument("--n", type=int, default=60)
    p.add_argument("--out", default="kg_sample.csv")
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(func=cmd_sample)
    p = sub.add_parser("score", help="precision from a labelled CSV")
    p.add_argument("csv")
    p.set_defaults(func=cmd_score)
    p = sub.add_parser("report", help="print the stored build report")
    p.add_argument("city")
    p.set_defaults(func=cmd_report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
