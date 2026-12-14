"""
Reading facts out of a city graph for the recommendation prompt, and
exporting the graph as JSON for the API.
"""
from collections import defaultdict

from .resolve import normalize_name
from .schema import PLACE_TYPES, RELATIONS


def _name(G, node):
    return G.nodes[node].get("name", node)


def place_index(G):
    """Lookup tables: Google place_id -> node, normalized name/alias -> node."""
    by_id, by_name = {}, {}
    for node, d in G.nodes(data=True):
        if d.get("type") not in PLACE_TYPES:
            continue
        if d.get("google_place_id"):
            by_id[d["google_place_id"]] = node
        for alias in [d.get("name"), *d.get("aliases", [])]:
            by_name.setdefault(normalize_name(alias), node)
    return by_id, by_name


def find_place_node(index, place):
    by_id, by_name = index
    return by_id.get(place.get("place_id")) or by_name.get(normalize_name(place.get("name")))


def format_fact(G, u, v, d):
    return (f"{_name(G, u)} -[{d['relation']}]-> {_name(G, v)} "
            f"(sources: {', '.join(d.get('sources', []))}; confidence {d.get('confidence', 0):.2f})")


def place_facts(G, node, max_facts=10):
    """The most confident facts touching one place (both directions), without duplicates."""
    city_key = G.graph.get("city_key")
    edges = list(G.out_edges(node, data=True)) + list(G.in_edges(node, data=True))
    edges = [e for e in edges if not (e[2]["relation"] == "LOCATED_IN" and e[1] == city_key)]
    edges.sort(key=lambda e: -e[2].get("confidence", 0))
    seen, out = set(), []
    for u, v, d in edges:
        if (u, d["relation"], v) in seen:
            continue
        seen.add((u, d["relation"], v))
        out.append(format_fact(G, u, v, d))
        if len(out) >= max_facts:
            break
    return out


def shared_connections(G, nodes, max_links=15):
    """
    Entities that several of the given places point to, e.g.
    "Red Fort, Jama Masjid share COMMISSIONED_BY -> Shah Jahan".
    These links are what make a graph more useful than separate descriptions.
    """
    city_key = G.graph.get("city_key")
    nodes = set(nodes)
    linked = defaultdict(set)
    for p in nodes:
        for _, target, d in G.out_edges(p, data=True):
            if target not in nodes and target != city_key:
                linked[(target, d["relation"])].add(p)
    shared = [(t, r, ps) for (t, r), ps in linked.items() if len(ps) >= 2]
    shared.sort(key=lambda x: (-len(x[2]), _name(G, x[0])))
    return [f"{', '.join(sorted(_name(G, p) for p in ps))} share {r} -> {_name(G, t)}"
            for t, r, ps in shared[:max_links]]


def build_context(G, places, max_facts_per_place=8):
    """
    Facts about the given Google places, for the LLM prompt.
    Returns (lines, number of places found in the graph).
    """
    if G is None or G.number_of_nodes() == 0:
        return [], 0
    index = place_index(G)
    found, lines = [], []
    for place in places:
        node = find_place_node(index, place)
        if node is None:
            continue
        found.append(node)
        lines.extend(place_facts(G, node, max_facts_per_place))
    lines.extend(shared_connections(G, found))
    return lines, len(found)


def neighborhood(G, focus, depth=1):
    """The part of the graph within `depth` hops of `focus` (in either direction)."""
    import networkx as nx
    if focus not in G:
        return None
    nodes = nx.single_source_shortest_path_length(G.to_undirected(as_view=True), focus, cutoff=depth)
    sub = G.subgraph(nodes).copy()
    sub.graph.update(G.graph)
    return sub


def graph_to_json(G, min_confidence=0.0):
    """Nodes and edges in a shape a frontend graph view can draw directly."""
    nodes = [{"id": n, **{k: v for k, v in d.items() if k != "cities"}} for n, d in G.nodes(data=True)]
    edges = [{"source": u, "target": v, "relation": d["relation"],
              "label": RELATIONS.get(d["relation"]).description if d["relation"] in RELATIONS else d["relation"],
              "sources": d.get("sources", []), "confidence": d.get("confidence"),
              "evidence": d.get("evidence", [])}
             for u, v, d in G.edges(data=True) if d.get("confidence", 0) >= min_confidence]
    return {"city": G.graph.get("city"), "nodes": nodes, "edges": edges}
