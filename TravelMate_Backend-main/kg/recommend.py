"""
Ranking places with Personalized PageRank, and explaining each recommendation
with a path in the graph.

Personalized PageRank (PPR): a random walker starts at the user's interest
nodes (the seeds), follows edges (more often the more confident ones), and with
probability 1 - alpha jumps back to a seed. How often it visits a place is that
place's score. Places close to many interests, through confident facts, score
highest. This is the retrieval idea behind HippoRAG (Gutierrez et al., 2024).

Explanation: for each place, the strongest path from a seed to it, where an
edge's strength is its confidence and every extra hop costs a little. The path
is shown as facts: "Red Fort was commissioned or founded by Shah Jahan".
"""
import math
import os

import networkx as nx

from .resolve import normalize_name
from .retrieve import find_place_node, place_index
from .schema import RELATIONS

PPR_ALPHA = float(os.getenv("KG_PPR_ALPHA", "0.5"))  # 0.5 keeps the walk close to the seeds
MAX_PATH_HOPS = 3
PICK_METHOD = "picked"   # seeds made from places the user put in the trip
PICK_WEIGHT = float(os.getenv("KG_PICK_WEIGHT", "0.7"))  # a pick counts a bit less than a typed interest
HOP_PENALTY = 0.3      # extra cost per hop, so short explanations win


def walk_graph(G):
    """
    Undirected weighted view of the graph for the random walk.
    The City node is left out: every place is LOCATED_IN it, so it would make
    every place look equally related to everything.
    """
    city_key = G.graph.get("city_key")
    H = nx.Graph()
    H.add_nodes_from(n for n in G.nodes if n != city_key)
    for u, v, d in G.edges(data=True):
        if city_key in (u, v) or u == v:
            continue
        w = float(d.get("confidence") or 0.5)
        if H.has_edge(u, v):
            H[u][v]["weight"] = max(H[u][v]["weight"], w)
        else:
            H.add_edge(u, v, weight=w)
    return H


def restart_distribution(seeds):
    """
    How much of the walk restarts at each seed. Every phrase the user wrote gets a
    share equal to its best match's weight, split among its matches in proportion
    to their weights. So "architecture" with 3 vague matches can't outweigh
    "Shah Jahan" with one exact match.
    """
    by_phrase = {}
    for s in seeds:
        by_phrase.setdefault(s["phrase"], []).append(s)
    mass = {}
    for group in by_phrase.values():
        total = sum(s["weight"] for s in group)
        best = max(s["weight"] for s in group)
        for s in group:
            if total > 0:
                mass[s["node"]] = mass.get(s["node"], 0.0) + best * s["weight"] / total
    return mass


def personalized_pagerank(H, seeds, alpha=PPR_ALPHA, tol=1e-10, max_iter=200):
    """
    Scores for all nodes (they sum to 1), by power iteration:

        r = (1 - alpha) * p  +  alpha * (r spread along edges, in proportion to weight)

    p is the restart distribution: the seeds, in proportion to their weights.
    With no usable seeds p is uniform, which is ordinary PageRank. A node with no
    edges sends its score back to p.
    """
    nodes = list(H)
    if not nodes:
        return {}
    p = {n: m for n, m in restart_distribution(seeds).items() if n in H and m > 0}
    if not p:
        p = {n: 1.0 for n in nodes}
    total = sum(p.values())
    p = {n: p.get(n, 0.0) / total for n in nodes}
    strength = {n: sum(d["weight"] for _, _, d in H.edges(n, data=True)) for n in nodes}

    r = dict(p)
    for _ in range(max_iter):
        nxt = {n: (1 - alpha) * p[n] for n in nodes}
        dangling = 0.0
        for u in nodes:
            if strength[u] == 0:
                dangling += r[u]
                continue
            share = alpha * r[u] / strength[u]
            for _, v, d in H.edges(u, data=True):
                nxt[v] += share * d["weight"]
        for n in nodes:
            nxt[n] += alpha * dangling * p[n]
        if sum(abs(nxt[n] - r[n]) for n in nodes) < tol:
            return nxt
        r = nxt
    return r


def _edge_cost(u, v, d):
    return -math.log(max(d.get("weight", 0.5), 1e-3)) + HOP_PENALTY


def _best_directed_edge(G, a, b):
    """The most confident original (directed) edge between a and b, either way."""
    best = None
    for u, v in ((a, b), (b, a)):
        for rel, d in (G.get_edge_data(u, v) or {}).items():
            if best is None or d.get("confidence", 0) > best[2].get("confidence", 0):
                best = (u, v, d)
    return best


def path_facts(G, path):
    facts = []
    for a, b in zip(path, path[1:]):
        found = _best_directed_edge(G, a, b)
        if not found:
            continue
        u, v, d = found
        rel = d["relation"]
        facts.append({
            "from_id": u, "to_id": v,
            "from": G.nodes[u].get("name", u), "relation": rel, "to": G.nodes[v].get("name", v),
            "label": RELATIONS[rel].description if rel in RELATIONS else rel,
            "confidence": d.get("confidence"), "sources": d.get("sources", []),
        })
    return facts


def explain(G, H, place_node, seeds):
    """
    The strongest seed -> place path, as a dict with the facts on the path and a
    sentence, or None if no interest is within MAX_PATH_HOPS.
    """
    seed_by_node = {s["node"]: s for s in seeds if s["node"] in H}
    if not seed_by_node or place_node not in H:
        return None
    # The place itself may be a seed (the user named it, or its name contains an
    # interest word); that competes with the paths from the other seeds.
    direct = seed_by_node.get(place_node)
    # A reason must not go through another attraction ("you like Shah Jahan, and
    # Red Fort was built by him, and Red Fort is near this place" is no reason).
    allowed = [n for n in H if G.nodes[n].get("type") != "Attraction"
               or n == place_node or n in seed_by_node]
    dist, paths = nx.single_source_dijkstra(H.subgraph(allowed), place_node,
                                            cutoff=MAX_PATH_HOPS * 3, weight=_edge_cost)
    best = None
    for node, s in seed_by_node.items():
        if node == place_node or node not in paths or len(paths[node]) - 1 > MAX_PATH_HOPS:
            continue
        strength = s["weight"] * math.exp(-dist[node])
        if best is None or strength > best[0]:
            best = (strength, node)
    if direct and (best is None or direct["weight"] >= best[0] or direct["method"] == PICK_METHOD):
        named = normalize_name(direct["phrase"]) == normalize_name(direct["name"])
        if direct["method"] == PICK_METHOD:
            text = "In your trip."
        elif named:
            text = f'You asked for "{direct["phrase"]}".'
        else:
            text = f'Its name matches your interest "{direct["phrase"]}".'
        return {"interest": direct["phrase"], "matched": direct["name"], "matched_type": direct["type"],
                "strength": direct["weight"], "path": [], "text": text, "via_pick": direct["method"] == PICK_METHOD}
    if best is None:
        return None
    strength, seed_node = best
    s = seed_by_node[seed_node]
    facts = path_facts(G, list(reversed(paths[seed_node])))   # seed -> place reads better
    sentence = "; ".join(f'{f["from"]} {f["label"]} {f["to"]}' for f in facts)
    if s["method"] == PICK_METHOD:
        text = f'Similar to your pick "{s["name"]}": {sentence}.'
    else:
        same = s["phrase"].lower() == (s["name"] or "").lower()
        text = f'Matches your interest "{s["phrase"]}"' + ("" if same else f' ({s["name"]})') + f": {sentence}."
    return {"interest": s["phrase"], "matched": s["name"], "matched_type": s["type"],
            "strength": round(strength, 4), "path": facts, "text": text,
            "via_pick": s["method"] == PICK_METHOD}


def pick_seeds(G, places, picked_place_ids):
    """
    Seeds for the places the user already put in the trip. Walks restarting at
    them reach similar places: pick two forts, and other forts rise.
    """
    index = place_index(G)
    seeds = []
    for p in places:
        if p.get("place_id") in picked_place_ids:
            node = find_place_node(index, p)
            if node is not None:
                d = G.nodes[node]
                seeds.append({"node": node, "name": d.get("name"), "type": d.get("type"),
                              "weight": PICK_WEIGHT, "phrase": d.get("name"), "method": PICK_METHOD})
    return seeds


def rank_places(G, places, seeds, top_k=5):
    """
    Rank Google places for the user. Returns new place dicts, best first, with
      kg: {"score", "rank", "in_graph", "explanation"}  and  selected: True/False.
    score is the place's PPR score divided by the best place's (so 0..1).
    Places missing from the graph keep their Google order, after the others.
    """
    if G is None or G.number_of_nodes() == 0:
        return [{**p, "selected": i < top_k, "kg": {"score": None, "rank": i + 1, "in_graph": False,
                                                     "explanation": None}}
                for i, p in enumerate(places)]
    H = walk_graph(G)
    ppr = personalized_pagerank(H, seeds)
    index = place_index(G)
    nodes = [find_place_node(index, p) for p in places]
    raw = [ppr.get(n, 0.0) if n is not None else 0.0 for n in nodes]
    top = max(raw, default=0.0) or 1.0
    order = sorted(range(len(places)),
                   key=lambda i: (nodes[i] is None, -raw[i], -(places[i].get("rating") or 0), i))
    ranked = []
    for rank, i in enumerate(order, start=1):
        in_graph = nodes[i] is not None
        explanation = explain(G, H, nodes[i], seeds) if in_graph else None
        ranked.append({
            **places[i],
            # pre-select the top places, but only those we can explain (when the
            # user gave interests): an unexplained pick is a guess
            "selected": rank <= top_k and in_graph and (explanation is not None or not seeds),
            "kg": {"score": round(raw[i] / top, 4) if in_graph else None, "rank": rank,
                   "in_graph": in_graph, "explanation": explanation},
        })
    return ranked
