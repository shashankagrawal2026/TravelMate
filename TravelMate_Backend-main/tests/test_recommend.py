"""
Tests for Phase 2: interest matching, Personalized PageRank ranking, path
explanations, and the /api/top-places + /api/feedback routes. Offline.

Run from TravelMate_Backend-main:   venv/bin/python -m pytest tests -q
"""
import math

import networkx as nx
import pytest

from kg.interests import match_interests, split_phrases, stem
from kg.recommend import rank_places, walk_graph
from kg.store import MemoryKGStore

CITY = "Delhi"


def small_graph():
    """A hand-made Delhi graph with known structure."""
    G = nx.MultiDiGraph(city=CITY, city_key="city_delhi")

    def node(key, name, ntype, **extra):
        G.add_node(key, name=name, type=ntype, aliases=[name], **extra)

    def fact(u, rel, v, conf, sources=("wikidata",)):
        G.add_edge(u, v, key=rel, relation=rel, confidence=conf, sources=list(sources))

    node("city_delhi", "Delhi", "City")
    places = [("red", "Red Fort", 4.5), ("jama", "Jama Masjid", 4.4), ("lotus", "Lotus Temple", 4.6),
              ("gate", "India Gate", 4.6), ("cc", "Chandni Chowk", 4.3)]
    for key, name, rating in places:
        node(key, name, "Attraction", google_place_id=f"g-{key}", rating=rating, in_google=True)
        fact(key, "LOCATED_IN", "city_delhi", 0.99, ["google"])
    node("shah", "Shah Jahan", "Person")
    node("mughal", "Mughal Empire", "Era")
    node("fort", "fort", "Category")
    node("temple", "temple", "Category")
    node("bahai", "Baháʼí Faith", "Religion")
    node("food", "street food", "Theme")
    node("memorial", "war memorial", "Category")
    node("lutyens", "Edwin Lutyens", "Person")
    fact("red", "COMMISSIONED_BY", "shah", 0.99)
    fact("jama", "COMMISSIONED_BY", "shah", 0.99)
    fact("red", "BUILT_IN_ERA", "mughal", 0.9)
    fact("shah", "RULED_DURING", "mughal", 0.9)
    fact("red", "INSTANCE_OF", "fort", 0.95)
    fact("lotus", "INSTANCE_OF", "temple", 0.95)
    fact("lotus", "ASSOCIATED_WITH_RELIGION", "bahai", 0.95)
    fact("cc", "KNOWN_FOR", "food", 0.75, ["gemini_evidence"])
    fact("jama", "KNOWN_FOR", "food", 0.45, ["gemini"])
    fact("gate", "INSTANCE_OF", "memorial", 0.95)
    fact("gate", "DESIGNED_BY", "lutyens", 0.95)
    return G


def google_places(extra_unknown=True):
    """What Google returns: the graph's places plus one the graph doesn't know."""
    G = small_graph()
    places = [{"place_id": d["google_place_id"], "name": d["name"], "rating": d["rating"]}
              for _, d in G.nodes(data=True) if d.get("in_google")]
    if extra_unknown:
        places.append({"place_id": "g-new", "name": "Brand New Mall", "rating": 4.9})
    return places


def names(ranked):
    return [p["name"] for p in ranked]


# ---------------------------------------------------------------- interests
def test_split_phrases():
    assert split_phrases("I love Mughal history, forts and street food!") == \
        ["i love mughal history", "forts", "street food"]
    assert split_phrases("") == []
    assert split_phrases("and, or") == []


@pytest.mark.parametrize("word,expected", [
    ("forts", "fort"), ("churches", "church"), ("galleries", "gallery"), ("gardens", "garden"),
    ("class", "class"), ("campus", "campus"), ("oasis", "oasis"), ("bus", "bus"),
])
def test_stem(word, expected):
    assert stem(word) == expected


def test_lexical_matching_without_embeddings():
    seeds = match_interests(small_graph(), "forts and street food", embed_fn=None)
    by_name = {s["name"]: s for s in seeds}
    assert by_name["fort"]["weight"] == 1.0 and by_name["fort"]["method"] == "lexical"
    assert by_name["street food"]["weight"] == 1.0
    assert "Delhi" not in by_name           # the City is never a seed


def fake_embed(texts):
    """
    Deterministic 'embeddings': one dimension per topic word, plus a small part
    unique to each text, so texts without a shared topic are not similar.
    """
    import hashlib
    topics = ["mughal", "food", "relig", "war"]
    out = []
    for t in texts:
        low = t.lower()
        own = [0.0] * 64
        own[int(hashlib.md5(low.encode()).hexdigest(), 16) % 64] = 0.3
        v = [1.0 if k in low else 0.0 for k in topics] + own
        n = sum(x * x for x in v) ** 0.5
        out.append([x / n for x in v])
    return out


def test_embedding_matching_finds_related_nodes():
    # "Mughal history" shares one word with "Mughal Empire" (weak lexical match),
    # but the embedding says they are the same topic -> strong seed
    seeds = match_interests(small_graph(), "Mughal history", embed_fn=fake_embed)
    top = seeds[0]
    assert top["name"] == "Mughal Empire" and top["method"] == "embedding" and top["weight"] == 1.0


def test_embedding_failure_falls_back_to_words():
    def broken(texts):
        raise RuntimeError("503")
    seeds = match_interests(small_graph(), "forts", embed_fn=broken, log=lambda *a: None)
    # exact match on the category, partial match on the attraction's name
    assert [(s["name"], s["weight"], s["method"]) for s in seeds] == \
        [("fort", 1.0, "lexical"), ("Red Fort", 0.45, "lexical")]


def test_phrases_are_embedded_with_the_whole_sentence():
    seen = []

    def spy(texts):
        seen.extend(texts)
        return fake_embed(texts)
    match_interests(small_graph(), "Mughal history and food", embed_fn=spy)
    assert "food (context: Mughal history and food)" in seen
    seen.clear()
    match_interests(small_graph(), "food", embed_fn=spy)
    assert seen[0] == "food"            # one phrase: no context needed


def test_partial_word_match_needs_the_meaning_to_fit():
    G = small_graph()
    G.add_node("wfood", name="war food rations", type="Theme", aliases=["war food rations"])
    # "street food": shares "food" with "war food rations", but the fake embedding
    # puts it on topics food+war -> lower than the real match
    seeds = {s["name"]: s for s in match_interests(G, "street food", embed_fn=fake_embed)}
    assert seeds["street food"]["weight"] == 1.0
    assert "war food rations" not in seeds          # shared word, wrong meaning: dropped
    # without embeddings the shared word alone lets it in, with a low weight
    words_only = {s["name"]: s for s in match_interests(G, "street food", embed_fn=None)}
    assert words_only["war food rations"]["weight"] == 0.45


def test_restart_mass_is_shared_within_a_phrase():
    from kg.recommend import restart_distribution
    seeds = [{"node": "a", "phrase": "architecture", "weight": 0.9},
             {"node": "b", "phrase": "architecture", "weight": 0.9},
             {"node": "c", "phrase": "architecture", "weight": 0.9},
             {"node": "shah", "phrase": "shah jahan", "weight": 1.0}]
    mass = restart_distribution(seeds)
    assert mass["shah"] == 1.0
    assert round(mass["a"] + mass["b"] + mass["c"], 6) == 0.9   # the phrase's share, split 3 ways


# ------------------------------------------------------------------ ranking
def test_walk_graph_leaves_out_the_city():
    H = walk_graph(small_graph())
    assert "city_delhi" not in H
    assert H["cc"]["food"]["weight"] == 0.75


def test_forts_puts_red_fort_first_with_explanation():
    G = small_graph()
    seeds = match_interests(G, "forts", embed_fn=None)
    ranked = rank_places(G, google_places(), seeds, top_k=2)
    assert ranked[0]["name"] == "Red Fort"
    assert ranked[0]["kg"]["score"] == 1.0 and ranked[0]["selected"]
    exp = ranked[0]["kg"]["explanation"]
    assert exp["path"] == [{"from_id": "red", "to_id": "fort",
                            "from": "Red Fort", "relation": "INSTANCE_OF", "to": "fort", "label": "is a",
                            "confidence": 0.95, "sources": ["wikidata"]}]
    assert exp["text"] == 'Matches your interest "forts" (fort): Red Fort is a fort.'


def test_confidence_matters_street_food():
    G = small_graph()
    ranked = rank_places(G, google_places(), match_interests(G, "street food"), top_k=2)
    order = names(ranked)
    # both are KNOWN_FOR street food, but Chandni Chowk's fact is more confident
    assert order.index("Chandni Chowk") < order.index("Jama Masjid")
    assert order[:2] == ["Chandni Chowk", "Jama Masjid"]


def test_multi_hop_explanation():
    G = small_graph()
    seeds = [{"node": "mughal", "name": "Mughal Empire", "type": "Era", "weight": 1.0,
              "phrase": "mughal empire", "method": "lexical"}]
    ranked = rank_places(G, google_places(), seeds, top_k=3)
    assert set(names(ranked)[:2]) == {"Red Fort", "Jama Masjid"}
    jama = next(p for p in ranked if p["name"] == "Jama Masjid")
    path = jama["kg"]["explanation"]["path"]
    # Mughal Empire <- Shah Jahan ruled during it <- he commissioned Jama Masjid
    assert [f["relation"] for f in path] == ["RULED_DURING", "COMMISSIONED_BY"]


def test_explanations_do_not_go_through_other_places():
    G = small_graph()
    seeds = match_interests(G, "Shah Jahan")
    ranked = rank_places(G, google_places(), seeds, top_k=5)
    for p in ranked:
        exp = p["kg"]["explanation"]
        if exp is None:
            continue
        stops = {f["from"] for f in exp["path"]} | {f["to"] for f in exp["path"]}
        other_places = stops & {"Red Fort", "Jama Masjid", "Lotus Temple", "India Gate",
                                "Chandni Chowk"} - {p["name"]}
        assert not other_places, (p["name"], exp["text"])
    # India Gate has nothing to do with Shah Jahan: no explanation, not pre-selected
    gate = next(p for p in ranked if p["name"] == "India Gate")
    assert gate["kg"]["explanation"] is None and not gate["selected"]
    assert [p["name"] for p in ranked if p["selected"]] == ["Red Fort", "Jama Masjid"]


def test_naming_a_place_ranks_it_first():
    G = small_graph()
    ranked = rank_places(G, google_places(), match_interests(G, "India Gate"), top_k=1)
    assert ranked[0]["name"] == "India Gate"
    assert ranked[0]["kg"]["explanation"]["text"] == 'You asked for "india gate".'


def test_places_missing_from_graph_come_last_and_are_not_preselected():
    G = small_graph()
    ranked = rank_places(G, google_places(), match_interests(G, "forts"), top_k=10)
    assert ranked[-1]["name"] == "Brand New Mall"
    assert ranked[-1]["kg"] == {"score": None, "rank": 6, "in_graph": False, "explanation": None}
    assert not ranked[-1]["selected"]


def test_no_interests_still_ranks():
    G = small_graph()
    ranked = rank_places(G, google_places(extra_unknown=False), [], top_k=2)
    assert len(ranked) == 5 and sum(p["selected"] for p in ranked) == 2
    assert all(p["kg"]["explanation"] is None for p in ranked)


def test_no_graph_keeps_google_order():
    ranked = rank_places(None, google_places(), [], top_k=2)
    assert names(ranked) == names(google_places())
    assert [p["selected"] for p in ranked[:3]] == [True, True, False]


# ---------------------------------------------------------- API (main.py)
@pytest.fixture
def api(monkeypatch):
    main = pytest.importorskip("main")
    store = MemoryKGStore()
    G = small_graph()
    store.save_city(CITY, G, {"nodes": G.number_of_nodes(), "edges": G.number_of_edges(),
                              "complete": True})
    monkeypatch.setattr(main, "get_kg_store", lambda: store)
    monkeypatch.setattr(main, "get_maps_places", lambda city, text="": google_places())
    monkeypatch.setattr(main, "embed_texts", fake_embed)
    monkeypatch.setattr(main, "add_place", lambda name: None)
    monkeypatch.setenv("KG_RANKER", "ppr")
    monkeypatch.setenv("KG_TOP_K", "2")
    return main, main.app.test_client(), store


REQUEST = {"source": "Mumbai", "destination": CITY, "departureDate": "2027-01-10",
           "returnDate": "2027-01-12", "budget": "20000", "description": "forts and street food"}


def test_top_places_returns_ranked_explained_places(api):
    main, client, store = api
    data = client.post("/api/top-places", json=REQUEST).get_json()
    assert data["ranker"] == "ppr"
    assert {s["name"] for s in data["interests"]} >= {"fort", "street food"}
    places = data["places"]
    assert len(places) == 6 and sum(p["selected"] for p in places) == 2
    assert places[0]["kg"]["explanation"]["text"].startswith("Matches your interest")
    assert "_google_order" not in places[0]
    session = store.list_sessions()[0]
    assert session["_key"] == data["recommendation_id"]
    assert session["ranking"] == [p["place_id"] for p in places]


def test_feedback_is_recorded(api):
    main, client, store = api
    rec_id = client.post("/api/top-places", json=REQUEST).get_json()["recommendation_id"]
    resp = client.post("/api/feedback", json={"recommendation_id": rec_id,
                                              "selected_place_ids": ["g-red", "g-lotus"]})
    assert resp.status_code == 200
    assert store.list_sessions()[0]["selected"] == ["g-red", "g-lotus"]
    assert client.post("/api/feedback", json={"recommendation_id": "nope"}).status_code == 400
    assert client.post("/api/feedback", json={"recommendation_id": "0" * 32,
                                              "selected_place_ids": []}).status_code == 404


def test_gemini_baseline_ranker(api, monkeypatch):
    main, client, store = api
    monkeypatch.setenv("KG_RANKER", "gemini")
    monkeypatch.setattr(main, "call_gemini_api", lambda *a, **k: '["Lotus Temple", "India Gate"]')
    data = client.post("/api/top-places", json=REQUEST).get_json()
    assert data["ranker"] == "gemini"
    assert names(data["places"])[:2] == ["Lotus Temple", "India Gate"]
    assert [p["selected"] for p in data["places"]][:3] == [True, True, False]
    # the rest keep Google's order
    assert names(data["places"])[2:] == ["Red Fort", "Jama Masjid", "Chandni Chowk", "Brand New Mall"]


def test_gemini_failure_falls_back_to_graph_ranking(api, monkeypatch):
    main, client, store = api
    monkeypatch.setenv("KG_RANKER", "gemini")

    def down(*a, **k):
        raise RuntimeError("503")
    monkeypatch.setattr(main, "call_gemini_api", down)
    data = client.post("/api/top-places", json=REQUEST).get_json()
    assert data["ranker"] == "ppr" and data["places"][0]["name"] in ("Red Fort", "Chandni Chowk")


def test_recommend_debug_endpoint(api):
    main, client, store = api
    data = client.get("/api/kg/Delhi/recommend?q=forts").get_json()
    assert data["ranking"][0]["name"] == "Red Fort"
    assert client.get("/api/kg/Nowhere/recommend?q=x").status_code == 404


# --------------------------------------------------------------- evaluation
def test_ranking_metrics():
    import importlib.util, pathlib
    path = pathlib.Path(__file__).parent.parent / "scripts" / "kg_eval.py"
    spec = importlib.util.spec_from_file_location("kg_eval", path)
    kg_eval = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kg_eval)

    m = kg_eval.ranking_metrics(["a", "b", "c", "d"], ["b", "d"], k=2)
    assert m["P@k"] == 0.5 and m["R@k"] == 0.5 and m["MRR"] == 0.5
    assert round(m["nDCG@k"], 4) == round((1 / math.log2(3)) / (1 + 1 / math.log2(3)), 4)
    perfect = kg_eval.ranking_metrics(["b", "d", "a"], ["b", "d"], k=2)
    assert perfect == {"P@k": 1.0, "R@k": 1.0, "MRR": 1.0, "nDCG@k": 1.0}

    sessions = [
        {"ranker": "ppr", "ranking": ["g1", "g2", "g3"], "selected": ["g1"],
         "candidates": [{"place_id": "g1", "rating": 4.0, "google_rank": 3},
                        {"place_id": "g2", "rating": 4.9, "google_rank": 1},
                        {"place_id": "g3", "rating": 4.5, "google_rank": 2}]},
        {"ranker": "ppr", "ranking": ["g1"], "selected": None, "candidates": []},  # no choice yet
    ]
    results = kg_eval.evaluate_sessions(sessions, k=1)
    assert results["ppr (shown)"]["sessions"] == 1 and results["ppr (shown)"]["MRR"] == 1.0
    assert results["baseline: Google order"]["MRR"] == 1 / 3
    assert results["baseline: Google rating"]["MRR"] == 1 / 3
    assert 0.5 < results["baseline: random"]["MRR"] < 0.7    # expected 11/18 = 0.61



# ------------------------------------------------- Phase 3: picks and graph view
def test_picks_pull_similar_places_up():
    from kg.recommend import pick_seeds
    G = small_graph()
    places = google_places()
    before = names(rank_places(G, places, [], top_k=2))
    # the user put Red Fort in the trip: Jama Masjid (also Shah Jahan's) should rise
    seeds = pick_seeds(G, places, {"g-red"})
    assert [(s["name"], s["method"]) for s in seeds] == [("Red Fort", "picked")]
    after = rank_places(G, places, seeds, top_k=2)
    assert names(after).index("Jama Masjid") < before.index("Jama Masjid")
    jama = next(p for p in after if p["name"] == "Jama Masjid")
    exp = jama["kg"]["explanation"]
    assert exp["via_pick"] and exp["text"].startswith('Similar to your pick "Red Fort":')
    assert "Shah Jahan" in exp["text"]
    red = next(p for p in after if p["name"] == "Red Fort")
    assert red["kg"]["explanation"]["text"] == "In your trip."


def test_neighborhood():
    from kg.retrieve import neighborhood
    G = small_graph()
    sub = neighborhood(G, "shah", depth=1)
    assert set(sub) == {"shah", "red", "jama", "mughal"}
    assert sub.graph["city_key"] == "city_delhi"
    assert set(neighborhood(G, "shah", depth=2)) > set(sub)
    assert neighborhood(G, "nobody", 1) is None


def test_rerank_endpoint(api):
    main, client, store = api
    body = {"description": "", "places": google_places(), "selected_place_ids": ["g-red"]}
    data = client.post("/api/kg/Delhi/rerank", json=body).get_json()
    assert data["ranking"][0]["name"] == "Red Fort"          # the pick itself
    assert data["ranking"][1]["name"] == "Jama Masjid"       # the most similar place
    assert data["ranking"][1]["explanation"]["via_pick"]
    assert client.post("/api/kg/Delhi/rerank", json={"places": "x"}).status_code == 400
    assert client.post("/api/kg/Nowhere/rerank", json={"places": [], "selected_place_ids": []}).status_code == 404


def test_graph_endpoint_focus(api):
    main, client, store = api
    data = client.get("/api/kg/Delhi?focus=shah&depth=1").get_json()
    assert {n["id"] for n in data["nodes"]} == {"shah", "red", "jama", "mughal"}
    assert client.get("/api/kg/Delhi?focus=nobody").status_code == 404
    assert client.get("/api/kg/Delhi?depth=abc").status_code == 400
