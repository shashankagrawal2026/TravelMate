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

Recommendation quality (Phase 2), from real use of the app:

     venv/bin/python scripts/kg_eval.py rank --k 5

   Every place search is saved with its ranking, and the places the user finally
   chose (sent when they open the itinerary planner). This scores each ranker
   against those choices: precision@k, recall@k, MRR and nDCG@k, next to simple
   baselines (Google's order, Google rating, random). With KG_RANKER=ab in .env,
   half the searches use the graph ranker and half the Gemini baseline, so the two
   can be compared on the same kind of traffic.

   Caveat (presentation bias): users see the ranker's order and its pre-selected
   places, which nudges their choices towards that ranker. Compare rankers with
   the A/B setting rather than against the offline baselines alone.
"""
import argparse
import csv
import json
import math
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


# --------------------------------------------------------- ranking metrics
def ranking_metrics(ranking, relevant, k):
    """precision@k, recall@k, reciprocal rank and nDCG@k for one ranked list (binary relevance)."""
    relevant = set(relevant)
    top = ranking[:k]
    hits = [1 if pid in relevant else 0 for pid in top]
    first = next((i for i, pid in enumerate(ranking, start=1) if pid in relevant), None)
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(relevant))))
    return {
        "P@k": sum(hits) / k,
        "R@k": sum(hits) / len(relevant),
        "MRR": 1 / first if first else 0.0,
        "nDCG@k": dcg / ideal if ideal else 0.0,
    }


def baseline_rankings(session, rng, n_random=200):
    """Rankings of the same candidates by simple methods (random: n_random shuffles)."""
    cands = session["candidates"]
    google = [c["place_id"] for c in sorted(cands, key=lambda c: c.get("google_rank") or 0)]
    rating = [c["place_id"] for c in sorted(cands, key=lambda c: (-(c.get("rating") or 0),
                                                                  c.get("google_rank") or 0))]
    randoms = []
    for _ in range(n_random):
        r = [c["place_id"] for c in cands]
        rng.shuffle(r)
        randoms.append(r)
    return {"baseline: Google order": [google], "baseline: Google rating": [rating],
            "baseline: random": randoms}


def evaluate_sessions(sessions, k=5, seed=7):
    """Average metrics per ranker over the sessions that have a final choice."""
    rng = random.Random(seed)
    totals, counts = defaultdict(lambda: defaultdict(float)), defaultdict(int)
    for s in sessions:
        chosen = [pid for pid in (s.get("selected") or []) if pid in set(s["ranking"])]
        if not chosen:
            continue
        lists = {f'{s.get("ranker", "ppr")} (shown)': [s["ranking"]], **baseline_rankings(s, rng)}
        for name, rankings in lists.items():
            for ranking in rankings:
                for metric, value in ranking_metrics(ranking, chosen, k).items():
                    totals[name][metric] += value / len(rankings)
            counts[name] += 1
    return {name: {m: v / counts[name] for m, v in metrics.items()} | {"sessions": counts[name]}
            for name, metrics in totals.items()}


def cmd_rank(args):
    sessions = get_kg_store().list_sessions()
    results = evaluate_sessions(sessions, k=args.k)
    done = sum(1 for s in sessions if s.get("selected"))
    print(f"Sessions: {len(sessions)} searches, {done} with a final choice.\n")
    if not results:
        sys.exit("No sessions with a final choice yet: use the app (choose places, open the planner).")
    k = args.k
    print(f"{'ranker':28s} {'sessions':>8s} {f'P@{k}':>7s} {f'R@{k}':>7s} {'MRR':>7s} {f'nDCG@{k}':>8s}")
    for name in sorted(results, key=lambda n: (n.startswith("baseline"), n)):
        r = results[name]
        print(f"{name:28s} {r['sessions']:8d} {r['P@k']:7.3f} {r['R@k']:7.3f} {r['MRR']:7.3f} {r['nDCG@k']:8.3f}")
    print("\nNote: users see the shown ranker's order, which favours it (presentation bias).")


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
    p = sub.add_parser("rank", help="score the recommendations against users' final choices")
    p.add_argument("--k", type=int, default=5)
    p.set_defaults(func=cmd_rank)
    p = sub.add_parser("report", help="print the stored build report")
    p.add_argument("city")
    p.set_defaults(func=cmd_report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
