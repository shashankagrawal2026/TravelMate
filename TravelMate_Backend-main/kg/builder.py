"""
Builds the knowledge graph for one city.

Pipeline (every step is counted in the build report):
  1. Google Maps      top places of the city (place_id, coordinates, rating)
  2. Wikipedia        page text + Wikidata ID + coordinates for the city and each place
  3. Entity linking   a page is accepted only if its coordinates are within 25 km of
                      Google's, and one Wikidata entity can't be claimed by two places
  4. Wikidata         curated facts: architect, commissioned by, style, heritage status,
                      era, category, religion, "part of", century built
  5. Gemini           softer facts (themes, activities, events, best time to visit) read
                      from the Wikipedia text, forced into the schema by a JSON schema;
                      each fact must quote its evidence, and quotes are checked
  6. Validation       every triple is checked against kg/schema.py
  7. Fusion           the same fact from several sources becomes one edge; its
                      confidence is a noisy-OR of the sources' confidences
"""
import json
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import networkx as nx

from . import sources
from .resolve import EntityResolver, normalize_name
from .schema import NODE_TYPES, RELATIONS, SCHEMA_VERSION, describe_schema, validate_triple

# How much one source alone is trusted
SOURCE_CONFIDENCE = {
    "google": 0.99,           # the place really is in this city
    "wikidata": 0.95,         # curated structured data, with a cited source
    "wikidata_unreferenced": 0.70,  # Wikidata statement that cites no source
    "gemini_evidence": 0.75,  # LLM fact whose quote was found in the source text
    "gemini": 0.45,           # LLM fact without a verified quote (general knowledge)
}


def fuse_confidence(source_names):
    """
    Noisy-OR over independent providers: 1 - prod(1 - c).
    Two variants from the same provider (gemini / gemini_evidence) are not
    independent, so only the best one of each provider counts.
    """
    best = {}
    for s in source_names:
        provider = s.split("_")[0]
        best[provider] = max(best.get(provider, 0.0), SOURCE_CONFIDENCE.get(s, 0.3))
    p_wrong = 1.0
    for c in best.values():
        p_wrong *= (1.0 - c)
    return round(1.0 - p_wrong, 4)


# Relations where a person acted on a building, so the person must have been
# alive around the time it was built
PERSON_TIME_RELATIONS = {"DESIGNED_BY", "COMMISSIONED_BY"}
POSTHUMOUS_YEARS = 30  # buildings are sometimes finished after the patron's death


def is_time_consistent(building, person):
    """
    False if the building was finished before the person was born, or more than
    POSTHUMOUS_YEARS after they died. Unknown dates count as consistent.
    """
    year = building.get("inception_year")
    born, died = person.get("birth_year"), person.get("death_year")
    if year is None:
        return True
    if born is not None and year < born:
        return False
    if died is not None and year > died + POSTHUMOUS_YEARS:
        return False
    return True


def evidence_is_verified(evidence, corpus_norm):
    """True if the quote (at least 3 words) appears in the source text."""
    ev = normalize_name(evidence)
    return len(ev.split()) >= 3 and ev in corpus_norm


def extraction_schema():
    """JSON schema for Gemini's structured output (only allowed relations and types)."""
    return {
        "type": "OBJECT",
        "properties": {
            "triples": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "subject": {"type": "STRING"},
                        "subject_type": {"type": "STRING", "enum": list(NODE_TYPES)},
                        "relation": {"type": "STRING", "enum": list(RELATIONS)},
                        "object": {"type": "STRING"},
                        "object_type": {"type": "STRING", "enum": list(NODE_TYPES)},
                        "evidence": {"type": "STRING"},
                    },
                    "required": ["subject", "subject_type", "relation", "object",
                                 "object_type", "evidence"],
                },
            }
        },
        "required": ["triples"],
    }


def extraction_prompt(city, known_entities, texts):
    known = "\n".join(f"- {name} ({etype})" for name, etype in known_entities)
    docs = "\n\n".join(f"### {name} (Wikipedia: {title})\n{text}" for name, title, text in texts)
    return f"""You are building a travel knowledge graph for {city}.

Allowed relations, written as (subject types) relation (object types):
{describe_schema()}

Known entities. When a fact is about one of these, use exactly this name:
{known}

Rules:
1. Use only the relations and node types listed above, and only allowed type pairs.
2. Prefer facts stated in the source texts. For those, "evidence" must be an exact quote
   of 3 to 25 words copied from the text.
3. You may add widely known travel facts that are not in the texts (activities, themes,
   cuisine, best time to visit). For those, set "evidence" to "".
4. Give 6 to 12 triples per attraction. Keep object names short and general so they can be
   shared between attractions (e.g. "Mughal history", "photography", "winter"), never sentences.
5. Do not repeat a triple, and do not restate the place's city.

Source texts:
{docs}
"""


class KGBuilder:
    """
    Builds a city graph. The outside services are passed in, so tests can
    replace them with fakes:
      llm(prompt, response_schema=...) -> str
      places_fn(city, search_text) -> list of Google-style place dicts
    """

    def __init__(self, llm, places_fn,
                 wiki_fn=sources.fetch_wikipedia,
                 entities_fn=sources.fetch_wikidata_entities,
                 labels_fn=sources.fetch_wikidata_labels,
                 max_places=8, workers=4, log=print):
        self.llm = llm
        self.places_fn = places_fn
        self.wiki_fn = wiki_fn
        self.entities_fn = entities_fn
        self.labels_fn = labels_fn
        self.max_places = max_places
        self.workers = workers
        self.log = log

    # ------------------------------------------------------------- helpers
    def _safe(self, errors, label, fn, *args, default=None):
        try:
            return fn(*args)
        except Exception as e:  # one failing source must not stop the build
            errors.append(f"{label}: {type(e).__name__}: {e}"[:300])
            return default

    # --------------------------------------------------------------- build
    def build(self, city):
        """Return (graph, report)."""
        started = time.time()
        errors = []
        resolver = EntityResolver()
        facts = defaultdict(lambda: {"sources": set(), "evidence": []})
        rejected = defaultdict(Counter)   # provider -> reason -> count

        def add_fact(s_key, relation, o_key, source, evidence=None):
            s_type = resolver.entities[s_key]["type"]
            o_type = resolver.entities[o_key]["type"]
            provider = source.split("_")[0]
            if s_key == o_key:
                rejected[provider]["self_loop"] += 1
                return False
            ok, reason = validate_triple(s_type, relation, o_type)
            if not ok:
                rejected[provider][reason] += 1
                return False
            if relation in PERSON_TIME_RELATIONS and not is_time_consistent(
                    resolver.entities[s_key], resolver.entities[o_key]):
                rejected[provider]["time_inconsistent"] += 1
                return False
            fact = facts[(s_key, relation, o_key)]
            fact["sources"].add(source)
            if evidence and evidence not in fact["evidence"]:
                fact["evidence"].append(evidence)
            return True

        # 1. Google Maps places
        places = self._safe(errors, "google_maps", self.places_fn, city, "Most Popular places in ",
                            default=[]) or []
        places = places[: self.max_places]
        self.log(f"[kg] {city}: {len(places)} places from Google Maps")

        # 2. Wikipedia for the city and every place (in parallel)
        queries = [city] + [f"{p['name']} {city}" for p in places]
        with ThreadPoolExecutor(self.workers) as pool:
            pages = list(pool.map(lambda q: self._safe(errors, f"wikipedia({q})", self.wiki_fn, q), queries))
        city_page, place_pages = pages[0], pages[1:]

        # 3a. One Wikidata entity may belong to one Google place only (the closest name)
        city_qid = (city_page or {}).get("qid")
        owner = {}
        for i, (p, w) in enumerate(zip(places, place_pages)):
            if w and w.get("qid") and w["qid"] != city_qid:
                score = _name_similarity(p["name"], w.get("title"))
                if w["qid"] not in owner or score > owner[w["qid"]][1]:
                    owner[w["qid"]] = (i, score)

        wanted = [w["qid"] for w in place_pages if w and w.get("qid")] + ([city_qid] if city_qid else [])
        wd = self._safe(errors, "wikidata_entities", self.entities_fn, wanted, default={}) or {}

        city_aliases = [city_page["title"]] if city_page and city_page.get("title") else []
        city_key = resolver.add(city, "City", qid=city_qid, aliases=city_aliases)

        # 3b. Link each place, checking coordinates
        linking = Counter()
        texts, linked_places, place_keys = [], [], []
        for i, (p, w) in enumerate(zip(places, place_pages)):
            loc = (p.get("geometry") or {}).get("location") or {}
            lat, lng = loc.get("lat"), loc.get("lng")
            qid = (w or {}).get("qid")
            entity = wd.get(qid) if qid else None
            status = "none"
            if qid and qid == city_qid:
                # Wikipedia had no page for this place and returned the city's page
                # (e.g. "Taj View Point ADA" -> "Agra"): keep it a place, without that link
                status, qid, entity, w = "city_page", None, None, None
            elif qid and owner.get(qid, (None,))[0] != i:
                status, qid, entity, w = "duplicate", None, None, None
            elif qid:
                coords = (w.get("lat"), w.get("lng")) if w.get("lat") is not None else (
                    sources.entity_coordinates(entity) if entity else None)
                if coords and lat is not None:
                    distance = sources.haversine_km(lat, lng, coords[0], coords[1])
                    if distance > sources.MAX_LINK_DISTANCE_KM:
                        status, qid, entity, w = "rejected_far", None, None, None
                    else:
                        status = "verified"
                else:
                    status = "unverified"
            linking[status] += 1

            aliases = [w["title"]] if w and w.get("title") else []
            if entity:
                aliases += [sources.entity_label(entity) or ""] + sources.entity_aliases(entity)
            key = resolver.add(
                p["name"], "Attraction", qid=qid, aliases=aliases,
                google_place_id=p.get("place_id"), address=p.get("formatted_address"),
                rating=p.get("rating"), user_ratings_total=p.get("user_ratings_total"),
                lat=lat, lng=lng, wikipedia_title=(w or {}).get("title"),
                description=sources.entity_description(entity) if entity else None,
                inception_year=sources.inception_year(entity) if entity else None,
                link_status=status, in_google=True,
            )
            place_keys.append(key)
            add_fact(key, "LOCATED_IN", city_key, "google")
            if w and w.get("extract"):
                texts.append((p["name"], w["title"], w["extract"]))
            if entity:
                linked_places.append((key, entity))

        # 4. Wikidata facts
        object_qids = {oq for _, e in linked_places for _, _, oq, _ in sources.wikidata_relations(e)}
        labels = self._safe(errors, "wikidata_labels", self.labels_fn, list(object_qids), default={}) or {}
        # Birth/death years of the people, for the time-consistency check
        person_qids = {oq for _, e in linked_places for _, t, oq, _ in sources.wikidata_relations(e)
                       if t == "Person"}
        people = self._safe(errors, "wikidata_people", self.entities_fn, list(person_qids),
                            default={}) if person_qids else {}
        wikidata_accepted = 0
        for key, entity in linked_places:
            for relation, obj_type, obj_qid, referenced in sources.wikidata_relations(entity):
                label = labels.get(obj_qid)
                if not label:
                    continue
                if relation == "INSTANCE_OF" and label.lower() in sources.GENERIC_CATEGORIES:
                    rejected["wikidata"]["generic_category"] += 1
                    continue
                person = (people or {}).get(obj_qid) or {}
                obj_key = resolver.add(label, obj_type, qid=obj_qid,
                                       birth_year=sources.claim_year(person, sources.BIRTH),
                                       death_year=sources.claim_year(person, sources.DEATH))
                wikidata_accepted += add_fact(key, relation, obj_key,
                                              "wikidata" if referenced else "wikidata_unreferenced")
            century = sources.century_label(sources.inception_year(entity))
            if century:
                wikidata_accepted += add_fact(key, "BUILT_IN_ERA", resolver.add(century, "Era"), "wikidata")

        # 5 + 6. LLM extraction, validated against the schema
        llm_stats = {"proposed": 0, "accepted": 0, "evidence_verified": 0}
        if texts:
            known = [(e["name"], e["type"]) for e in resolver.entities.values()]
            corpus_norm = normalize_name(" \n ".join(t for _, _, t in texts))
            prompt = extraction_prompt(city, known, texts)
            raw = self._safe(errors, "gemini_extraction",
                             lambda: self.llm(prompt, response_schema=extraction_schema()),
                             default=None)
            triples = _parse_triples(raw, errors)
            llm_stats["proposed"] = len(triples)
            for t in triples:
                subj, obj = str(t.get("subject", "")).strip(), str(t.get("object", "")).strip()
                s_type, o_type, relation = t.get("subject_type"), t.get("object_type"), t.get("relation")
                if not subj or not obj:
                    rejected["gemini"]["empty_name"] += 1
                    continue
                if len(obj.split()) > 8:
                    rejected["gemini"]["object_is_a_sentence"] += 1
                    continue
                ok, reason = validate_triple(s_type, relation, o_type)
                if not ok:
                    rejected["gemini"][reason] += 1
                    continue
                evidence = str(t.get("evidence") or "").strip()
                verified = evidence_is_verified(evidence, corpus_norm)
                s_key = resolver.add(subj, s_type)
                o_key = resolver.add(obj, o_type)
                if add_fact(s_key, relation, o_key, "gemini_evidence" if verified else "gemini",
                            evidence if verified else None):
                    llm_stats["accepted"] += 1
                    llm_stats["evidence_verified"] += verified

        # 7. Fusion -> graph
        G = nx.MultiDiGraph(city=city, city_key=city_key)
        used = {city_key, *place_keys}
        for (s, _, o) in facts:
            used.update((s, o))
        for key in used:
            e = resolver.entities[key]
            attrs = {k: v for k, v in e.items() if k not in ("key", "aliases")}
            G.add_node(key, aliases=sorted(e["aliases"]), **attrs)
        for (s, relation, o), f in facts.items():
            srcs = sorted(f["sources"])
            G.add_edge(s, o, key=relation, relation=relation, sources=srcs,
                       confidence=fuse_confidence(srcs), evidence=f["evidence"][:3],
                       evidence_verified="gemini_evidence" in srcs)

        report = self._report(city, G, started, places, linking, wikidata_accepted,
                              llm_stats, rejected, resolver, errors)
        self.log(f"[kg] {city}: built {report['nodes']} nodes, {report['edges']} edges "
                 f"in {report['seconds']}s")
        return G, report

    def _report(self, city, G, started, places, linking, wikidata_accepted,
                llm_stats, rejected, resolver, errors):
        source_counts, providers_per_edge = Counter(), Counter()
        for _, _, d in G.edges(data=True):
            source_counts.update(d["sources"])
            providers_per_edge[len({s.split("_")[0] for s in d["sources"]})] += 1
        return {
            "city": city,
            "schema_version": SCHEMA_VERSION,
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seconds": round(time.time() - started, 1),
            "nodes": G.number_of_nodes(),
            "edges": G.number_of_edges(),
            "places": len(places),
            "linking": dict(linking),
            "nodes_by_type": dict(Counter(d["type"] for _, d in G.nodes(data=True))),
            "edges_by_relation": dict(Counter(d["relation"] for _, _, d in G.edges(data=True))),
            "edges_by_source": dict(source_counts),
            "corroborated_edges": sum(n for k, n in providers_per_edge.items() if k >= 2),
            "wikidata": {"accepted": wikidata_accepted, "rejected": dict(rejected["wikidata"])},
            "llm": {**llm_stats, "rejected": dict(rejected["gemini"])},
            "resolver": dict(resolver.stats),
            "errors": errors,
            # False when a source failed; such a graph never replaces a complete one
            "complete": not errors,
        }


def _name_similarity(a, b):
    from difflib import SequenceMatcher
    return SequenceMatcher(None, normalize_name(a), normalize_name(b)).ratio()


def _parse_triples(raw, errors):
    if not raw:
        return []
    text = raw.strip()
    if "```" in text:  # in case the model wrapped the JSON anyway
        text = text.split("```")[1].removeprefix("json").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        try:
            data = json.loads(text[text.find("{"): text.rfind("}") + 1])
        except json.JSONDecodeError as e:
            errors.append(f"gemini_extraction: invalid JSON ({e})")
            return []
    triples = data.get("triples", []) if isinstance(data, dict) else data
    return [t for t in triples if isinstance(t, dict)]
