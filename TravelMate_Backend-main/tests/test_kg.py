"""
Tests for the knowledge-graph package (kg/). They run offline: Google Maps,
Wikipedia, Wikidata and Gemini are replaced with small fakes.

Run from TravelMate_Backend-main:   venv/bin/python -m pytest tests -q
"""
import json
import uuid

import pytest

from kg.builder import KGBuilder, evidence_is_verified, fuse_confidence
from kg.resolve import EntityResolver, normalize_name, slugify
from kg.retrieve import build_context, graph_to_json
from kg.schema import validate_triple
from kg.sources import century_label
from kg.store import ArangoKGStore, MemoryKGStore


# ------------------------------------------------------------------ helpers
def test_normalize_name_handles_apostrophes_accents_and_the():
    assert normalize_name("The Humayun’s Tomb!") == "humayuns tomb"
    assert normalize_name("Humayun's Tomb") == "humayuns tomb"
    assert normalize_name("Café  Coffee & Co.") == "cafe coffee and co"


def test_slugify_is_short_and_safe():
    slug = slugify("A" * 200)
    assert len(slug) <= 69 and slug.replace("_", "").isalnum()


@pytest.mark.parametrize("year,label", [
    (1648, "17th century"), (1900, "19th century"), (1901, "20th century"),
    (2011, "21st century"), (1111, "12th century"), (1012, "11th century"),
    (-250, "3rd century BCE"), (None, None),
])
def test_century_label(year, label):
    assert century_label(year) == label


def test_schema_validation():
    assert validate_triple("Attraction", "DESIGNED_BY", "Person") == (True, "")
    assert validate_triple("Person", "DESIGNED_BY", "Person") == (False, "bad_subject_type")
    assert validate_triple("Attraction", "DESIGNED_BY", "City") == (False, "bad_object_type")
    assert validate_triple("Attraction", "LIKES", "Person") == (False, "unknown_relation")
    assert validate_triple("Spaceship", "NEAR", "Attraction") == (False, "unknown_type")


def test_fuse_confidence_noisy_or():
    assert fuse_confidence(["google"]) == 0.99
    # two independent providers: 1 - (0.05 * 0.25)
    assert fuse_confidence(["wikidata", "gemini_evidence"]) == 0.9875
    # two variants of the same provider are not independent: best one counts
    assert fuse_confidence(["gemini", "gemini_evidence"]) == 0.75


def test_evidence_verification():
    corpus = normalize_name("The Red Fort was commissioned by Shah Jahan in 1638.")
    assert evidence_is_verified("commissioned by Shah Jahan", corpus)
    assert not evidence_is_verified("built by aliens", corpus)
    assert not evidence_is_verified("Shah", corpus)  # too short to prove anything


# ----------------------------------------------------------------- resolver
def test_resolver_merges_spellings_and_aliases():
    r = EntityResolver()
    k1 = r.add("Humayun’s Tomb", "Attraction", aliases=["Tomb of Humayun"])
    assert r.add("Humayun's Tomb", "Attraction") == k1       # apostrophe variant
    assert r.add("Tomb of Humayun", "Attraction") == k1      # alias
    assert r.add("Humayuns Tombb", "Attraction") == k1       # fuzzy (typo)
    assert len(r.entities) == 1


def test_resolver_keeps_incompatible_types_apart():
    r = EntityResolver()
    city = r.add("Delhi", "City")
    person = r.add("Delhi", "Person")
    assert city != person


def test_resolver_uses_wikidata_id_as_identity():
    r = EntityResolver()
    k = r.add("Red Fort", "Attraction", qid="Q45957")
    assert k == "wd_Q45957"
    assert r.add("Lal Qila", "Attraction", qid="Q45957") == k
    assert r.find("lal qila", "Attraction") == k


# ------------------------------------------------------------------ builder
CITY = "Delhi"
PLACES = [
    {"place_id": "g-red", "name": "Red Fort", "formatted_address": "Netaji Subhash Marg",
     "rating": 4.5, "geometry": {"location": {"lat": 28.6562, "lng": 77.2410}}},
    {"place_id": "g-jama", "name": "Jama Masjid", "rating": 4.4,
     "geometry": {"location": {"lat": 28.6507, "lng": 77.2334}}},
    # Wikipedia search returns the Red Fort page for this one too -> duplicate link
    {"place_id": "g-museum", "name": "Archaeological Museum Red Fort",
     "geometry": {"location": {"lat": 28.6560, "lng": 77.2400}}},
    # Wikipedia search finds a same-named place in another country -> rejected link
    {"place_id": "g-far", "name": "Lotus Garden",
     "geometry": {"location": {"lat": 28.55, "lng": 77.25}}},
]
WIKI = {
    "Delhi": {"title": "Delhi", "extract": "Delhi is the capital.", "qid": "Q1353",
              "lat": 28.61, "lng": 77.20},
    "Red Fort Delhi": {"title": "Red Fort", "qid": "Q45957", "lat": 28.6558, "lng": 77.2402,
                       "extract": "The Red Fort was commissioned by Shah Jahan in 1638. "
                                  "It hosts a light and sound show every evening."},
    "Jama Masjid Delhi": {"title": "Jama Masjid, Delhi", "qid": "Q194425", "lat": 28.6507,
                          "lng": 77.2334, "extract": "The mosque was built by Shah Jahan."},
    "Archaeological Museum Red Fort Delhi": {"title": "Red Fort", "qid": "Q45957",
                                             "lat": 28.6558, "lng": 77.2402,
                                             "extract": "The Red Fort was commissioned..."},
    "Lotus Garden Delhi": {"title": "Lotus Garden (Ohio)", "qid": "Q999", "lat": 40.0,
                           "lng": -83.0, "extract": "A garden in Ohio."},
}


def _claim(qid=None, time=None, refs=1):
    value = {"id": qid} if qid else {"time": time}
    return {"rank": "normal", "mainsnak": {"datavalue": {"value": value}},
            "references": [{"snaks": {}}] * refs}


WIKIDATA = {
    "Q1353": {"labels": {"en": {"value": "Delhi"}}},
    "Q45957": {"labels": {"en": {"value": "Red Fort"}},
               "aliases": {"en": [{"value": "Lal Qila"}]},
               "descriptions": {"en": {"value": "historic fort in Delhi"}},
               "claims": {"P88": [_claim("Q83672")], "P31": [_claim("Q57821"), _claim("Q570116")],
                          "P1435": [_claim("Q9259")], "P131": [_claim("Q1353")],
                          # plausible but cites no source -> lower confidence
                          "P149": [_claim("Q1477405", refs=0)],
                          "P571": [_claim(time="+1639-00-00T00:00:00Z")]}},
    "Q194425": {"labels": {"en": {"value": "Jama Masjid"}},
                "claims": {"P88": [_claim("Q83672"),
                                   # the kind of error found in real Wikidata (Humayun's Tomb):
                                   # unreferenced, and Goethe was born a century later
                                   _claim("Q5879", refs=0)],
                           "P140": [_claim("Q432")],
                           "P571": [_claim(time="+1656-00-00T00:00:00Z")]}},
    # people, with birth and death years
    "Q83672": {"labels": {"en": {"value": "Shah Jahan"}},
               "claims": {"P569": [_claim(time="+1592-01-05T00:00:00Z")],
                          "P570": [_claim(time="+1666-01-22T00:00:00Z")]}},
    "Q5879": {"labels": {"en": {"value": "Johann Wolfgang von Goethe"}},
              "claims": {"P569": [_claim(time="+1749-08-28T00:00:00Z")],
                         "P570": [_claim(time="+1832-03-22T00:00:00Z")]}},
}
LABELS = {"Q83672": "Shah Jahan", "Q5879": "Johann Wolfgang von Goethe",
          "Q1477405": "Indo-Islamic architecture", "Q57821": "fortification", "Q570116": "tourist attraction",
          "Q9259": "World Heritage Site", "Q1353": "Delhi", "Q432": "Islam"}

LLM_TRIPLES = [
    # corroborates Wikidata, quote is in the text, refers to the fort by its alias
    {"subject": "Lal Qila", "subject_type": "Attraction", "relation": "COMMISSIONED_BY",
     "object": "Shah Jahan", "object_type": "Person", "evidence": "commissioned by Shah Jahan"},
    {"subject": "Red Fort", "subject_type": "Attraction", "relation": "OFFERS_ACTIVITY",
     "object": "light and sound show", "object_type": "Activity",
     "evidence": "It hosts a light and sound show every evening"},
    # general knowledge, no quote
    {"subject": "Jama Masjid", "subject_type": "Attraction", "relation": "KNOWN_FOR",
     "object": "street food", "object_type": "Theme", "evidence": ""},
    # invalid: wrong subject type for the relation
    {"subject": "Shah Jahan", "subject_type": "Person", "relation": "DESIGNED_BY",
     "object": "Ustad Ahmad", "object_type": "Person", "evidence": ""},
    # invalid: unknown relation
    {"subject": "Red Fort", "subject_type": "Attraction", "relation": "LOVED_BY",
     "object": "tourists", "object_type": "Theme", "evidence": ""},
    # invalid: object is a sentence
    {"subject": "Red Fort", "subject_type": "Attraction", "relation": "KNOWN_FOR",
     "object": "being a very large red building that many people like to visit", "object_type": "Theme",
     "evidence": ""},
]


def make_builder(llm_triples=LLM_TRIPLES, llm_error=None):
    calls = {}

    def fake_llm(prompt, response_schema=None):
        calls["prompt"], calls["schema"] = prompt, response_schema
        if llm_error:
            raise llm_error
        return json.dumps({"triples": llm_triples})

    builder = KGBuilder(
        llm=fake_llm,
        places_fn=lambda city, text: PLACES,
        wiki_fn=lambda q: WIKI.get(q),
        entities_fn=lambda qids: {q: WIKIDATA[q] for q in qids if q in WIKIDATA},
        labels_fn=lambda qids: {q: LABELS[q] for q in qids if q in LABELS},
        log=lambda *a: None,
    )
    return builder, calls


def edge(G, s, rel, o):
    return G.get_edge_data(s, o, key=rel)


def test_build_links_places_and_checks_coordinates():
    G, report = make_builder()[0].build(CITY)
    assert report["linking"] == {"verified": 2, "duplicate": 1, "rejected_far": 1}
    assert G.nodes["wd_Q45957"]["link_status"] == "verified"
    # the city itself is linked to Wikidata, so P131 "Delhi" lands on the City node
    assert G.graph["city_key"] == "wd_Q1353" and G.nodes["wd_Q1353"]["type"] == "City"
    # the museum and the far-away garden stay as places, just without Wikidata facts
    museum = [n for n, d in G.nodes(data=True) if d.get("google_place_id") == "g-museum"][0]
    assert museum != "wd_Q45957" and G.nodes[museum]["link_status"] == "duplicate"


def test_place_whose_wikipedia_page_is_the_city_is_not_merged_with_the_city():
    # Real case (Agra): "Taj View Point ADA" has no page of its own, so Wikipedia search
    # returns the city's page. It is inside the city, so the distance check passes.
    builder = make_builder()[0]
    viewpoint = {"place_id": "g-view", "name": "Red Fort View Point",
                 "geometry": {"location": {"lat": 28.60, "lng": 77.21}}}
    builder.places_fn = lambda city, text: PLACES + [viewpoint]
    builder.wiki_fn = lambda q: WIKI["Delhi"] if q == "Red Fort View Point Delhi" else WIKI.get(q)
    G, report = builder.build(CITY)   # used to crash with KeyError: 'google'
    view = [n for n, d in G.nodes(data=True) if d.get("google_place_id") == "g-view"][0]
    assert view != G.graph["city_key"]
    assert G.nodes[view]["type"] == "Attraction" and G.nodes[view]["link_status"] == "city_page"
    assert edge(G, view, "LOCATED_IN", G.graph["city_key"])
    assert report["linking"]["city_page"] == 1


def test_build_fuses_wikidata_and_llm_facts():
    G, report = make_builder()[0].build(CITY)
    e = edge(G, "wd_Q45957", "COMMISSIONED_BY", "wd_Q83672")
    assert e["sources"] == ["gemini_evidence", "wikidata"]
    assert e["confidence"] == 0.9875 and e["evidence_verified"]
    assert report["corroborated_edges"] >= 1
    # the LLM wrote "Shah Jahan" without an ID; it resolved to the Wikidata person
    assert len([n for n, d in G.nodes(data=True) if d["type"] == "Person"]) == 1
    # inception 1639 -> Era node
    era = [n for n, d in G.nodes(data=True) if d.get("name") == "17th century"][0]
    assert edge(G, "wd_Q45957", "BUILT_IN_ERA", era)["sources"] == ["wikidata"]


def test_build_rejects_invalid_and_generic_triples():
    G, report = make_builder()[0].build(CITY)
    assert report["llm"]["proposed"] == 6
    assert report["llm"]["accepted"] == 3
    assert report["llm"]["evidence_verified"] == 2
    assert report["llm"]["rejected"] == {"bad_subject_type": 1, "unknown_relation": 1,
                                         "object_is_a_sentence": 1}
    assert report["wikidata"]["rejected"] == {"generic_category": 1, "time_inconsistent": 1}
    names = {d["name"] for _, d in G.nodes(data=True)}
    assert "tourist attraction" not in names and "fortification" in names
    unverified = [d for _, _, d in G.edges(data=True) if d["sources"] == ["gemini"]]
    assert len(unverified) == 1 and unverified[0]["confidence"] == 0.45


def test_llm_is_asked_for_schema_constrained_json():
    builder, calls = make_builder()
    builder.build(CITY)
    enum = calls["schema"]["properties"]["triples"]["items"]["properties"]["relation"]["enum"]
    assert "COMMISSIONED_BY" in enum and "LOVED_BY" not in enum
    # known entities are listed so the LLM reuses their exact names
    assert "- Red Fort (Attraction)" in calls["prompt"]
    assert "- Shah Jahan (Person)" in calls["prompt"]


def test_build_survives_llm_failure():
    G, report = make_builder(llm_error=RuntimeError("503 overloaded"))[0].build(CITY)
    assert report["llm"]["proposed"] == 0
    assert any("gemini_extraction" in e for e in report["errors"])
    assert edge(G, "wd_Q45957", "COMMISSIONED_BY", "wd_Q83672")["sources"] == ["wikidata"]


def test_time_consistency_and_unreferenced_claims():
    G, _ = make_builder()[0].build(CITY)
    names = {d["name"] for _, d in G.nodes(data=True)}
    assert "Johann Wolfgang von Goethe" not in names        # rejected: born after 1656
    assert G.nodes["wd_Q83672"]["birth_year"] == 1592
    style = edge(G, "wd_Q45957", "HAS_STYLE", "wd_Q1477405")
    assert style["sources"] == ["wikidata_unreferenced"] and style["confidence"] == 0.7


@pytest.mark.parametrize("year,born,died,ok", [
    (1639, 1592, 1666, True),    # built during his life
    (1690, 1592, 1666, True),    # finished 24 years after his death
    (1570, 1749, 1832, False),   # built before he was born
    (1750, 1592, 1666, False),   # 84 years after his death
    (None, 1749, 1832, True),    # unknown date: can't tell, keep it
])
def test_is_time_consistent(year, born, died, ok):
    from kg.builder import is_time_consistent
    assert is_time_consistent({"inception_year": year},
                              {"birth_year": born, "death_year": died}) is ok


# ---------------------------------------------------------------- retrieval
def test_context_has_place_facts_and_shared_entities():
    G, _ = make_builder()[0].build(CITY)
    lines, found = build_context(G, PLACES)
    assert found == 4
    text = "\n".join(lines)
    assert "Red Fort -[COMMISSIONED_BY]-> Shah Jahan" in text
    assert "Jama Masjid, Red Fort share COMMISSIONED_BY -> Shah Jahan" in text
    assert len(lines) == len(set(lines))  # no repeated facts
    assert "-[LOCATED_IN]-> Delhi" not in text  # trivial city edge is left out


def test_graph_json_filters_by_confidence():
    G, _ = make_builder()[0].build(CITY)
    data = graph_to_json(G, min_confidence=0.5)
    assert data["city"] == CITY
    assert all(e["confidence"] >= 0.5 for e in data["edges"])
    assert len(data["edges"]) < G.number_of_edges()


# -------------------------------------------------------------------- store
def test_memory_store_round_trip():
    G, report = make_builder()[0].build(CITY)
    store = MemoryKGStore()
    assert not store.has_city(CITY)
    store.save_city(CITY, G, report)
    assert store.has_city("delhi")
    G2 = store.load_city(CITY)
    assert G2.number_of_edges() == G.number_of_edges()
    assert store.list_cities()[0]["edges"] == G.number_of_edges()


@pytest.fixture
def arango_db():
    """A throw-away database in the local ArangoDB; skipped if ArangoDB is not running."""
    arango = pytest.importorskip("arango")
    try:
        client = arango.ArangoClient(hosts="http://localhost:8529")
        sys_db = client.db("_system", username="root", password="", verify=True)
    except Exception:
        pytest.skip("ArangoDB is not running on localhost:8529")
    name = f"travelmate_test_{uuid.uuid4().hex[:8]}"
    sys_db.create_database(name)
    try:
        yield client.db(name, username="root", password="")
    finally:
        sys_db.delete_database(name)


def test_arango_store_round_trip_and_rebuild(arango_db):
    G, report = make_builder()[0].build(CITY)
    store = ArangoKGStore(arango_db)
    store.save_city(CITY, G, report)
    assert store.has_city(CITY)

    G2 = store.load_city(CITY)
    assert G2.number_of_nodes() == G.number_of_nodes()
    assert G2.number_of_edges() == G.number_of_edges()
    assert G2.graph["city_key"] == "wd_Q1353"
    e = G2.get_edge_data("wd_Q45957", "wd_Q83672", key="COMMISSIONED_BY")
    assert e["confidence"] == 0.9875

    # a second city sharing Shah Jahan: the shared entity is stored once
    store.save_city("Agra", G, report)
    shah = arango_db.collection("kg_entities").get("wd_Q83672")
    assert sorted(shah["cities"]) == ["agra", "delhi"]

    # rebuilding Delhi with fewer facts removes Delhi's old-only edges
    G_small, report_small = make_builder(llm_triples=[])[0].build(CITY)
    store.save_city(CITY, G_small, report_small)
    assert store.load_city(CITY).number_of_edges() == G_small.number_of_edges()
    assert store.load_city("Agra").number_of_edges() == G.number_of_edges()


# ------------------------------------------------------------- HTTP retries
def test_get_retries_when_rate_limited(monkeypatch):
    from kg import sources

    class Resp:
        def __init__(self, status):
            self.status_code, self.headers = status, {"Retry-After": "0"}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)

        def json(self):
            return {"ok": True}

    replies = [Resp(429), Resp(429), Resp(200)]
    monkeypatch.setattr(sources.requests, "get", lambda *a, **k: replies.pop(0))
    assert sources._get("https://example.org", {}) == {"ok": True}
    assert replies == []


# ------------------------------------------------------------ partial builds
def test_partial_build_is_marked_and_retried_later(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from kg.store import is_usable

    G, report = make_builder(llm_error=RuntimeError("503 overloaded"))[0].build(CITY)
    assert report["complete"] is False
    store = MemoryKGStore()
    store.save_city(CITY, G, report)
    assert store.has_city(CITY)                     # fresh partial graph: use it for now

    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    store._meta["delhi"]["report"]["built_at"] = old
    assert not store.has_city(CITY)                 # 2 hours later: build it again
    monkeypatch.setenv("KG_PARTIAL_RETRY_MINUTES", "300")
    assert store.has_city(CITY)

    _, full = make_builder()[0].build(CITY)
    assert full["complete"] is True
    assert is_usable({"schema_version": full["schema_version"], "report": {**full, "built_at": old}})


def test_wikidata_answers_are_cached(monkeypatch, tmp_path):
    from kg import sources
    monkeypatch.setattr(sources, "CACHE_DIR", str(tmp_path))
    requested = []

    def fake_get(url, params):
        ids = params["ids"].split("|")
        requested.append(ids)
        return {"entities": {q: {"labels": {"en": {"value": f"label {q}"}}} for q in ids}}

    monkeypatch.setattr(sources, "_get", fake_get)
    assert sources.fetch_wikidata_labels(["Q1", "Q2"]) == {"Q1": "label Q1", "Q2": "label Q2"}
    assert sources.fetch_wikidata_labels(["Q2", "Q3"]) == {"Q2": "label Q2", "Q3": "label Q3"}
    assert requested == [["Q1", "Q2"], ["Q3"]]   # Q2 came from the cache
