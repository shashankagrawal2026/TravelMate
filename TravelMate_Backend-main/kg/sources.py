"""
Outside knowledge sources: Wikipedia (text) and Wikidata (structured facts).

Wikidata facts are curated by people, so they get a high confidence. Wikipedia
text is what the LLM reads to extract the softer facts (themes, activities...).
"""
import hashlib
import json
import math
import os
import time

import requests

WIKI_API = os.getenv("WIKIPEDIA_API_URL", "https://en.wikipedia.org/w/api.php")
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
# Wikipedia and Wikidata reject requests without a descriptive User-Agent
HEADERS = {"User-Agent": "TravelMate/1.0 (knowledge-graph builder; local dev)"}
TIMEOUT = 30

# Wikidata property -> (our relation, type of the object node)
WIKIDATA_PROPERTIES = {
    "P31":   ("INSTANCE_OF", "Category"),                 # instance of
    "P84":   ("DESIGNED_BY", "Person"),                   # architect
    "P88":   ("COMMISSIONED_BY", "Person"),               # commissioned by
    "P112":  ("COMMISSIONED_BY", "Person"),               # founded by
    "P149":  ("HAS_STYLE", "ArchitecturalStyle"),         # architectural style
    "P1435": ("HAS_HERITAGE_STATUS", "HeritageDesignation"),  # heritage designation
    "P140":  ("ASSOCIATED_WITH_RELIGION", "Religion"),    # religion
    "P361":  ("PART_OF", "Attraction"),                   # part of
    "P131":  ("LOCATED_IN", "Location"),                  # located in admin. territory
    "P2348": ("BUILT_IN_ERA", "Era"),                     # time period
}
INCEPTION = "P571"      # inception date -> "17th century" Era node
COORDINATES = "P625"
BIRTH, DEATH = "P569", "P570"  # used for the time-consistency check of people

# Very general "instance of" values that would connect everything to everything
GENERIC_CATEGORIES = {
    "building", "structure", "architectural structure", "tourist attraction",
    "visitor attraction", "geographic location", "geographic entity", "place",
    "location", "organization", "facility", "human-geographic territorial entity",
}

# A Wikipedia/Wikidata link is rejected if its coordinates are further than this
# from where Google Maps puts the place (the search found a different place).
MAX_LINK_DISTANCE_KM = 25


# Wikidata answers are cached on disk, so rebuilding a city doesn't fetch the same
# entities again (and doesn't run into Wikidata's rate limit)
CACHE_DIR = os.getenv("KG_CACHE_DIR", os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), ".kg_cache"))
CACHE_DAYS = float(os.getenv("KG_CACHE_DAYS", "7"))


def _cache_path(qid, props):
    tag = hashlib.sha1(props.encode()).hexdigest()[:8]
    return os.path.join(CACHE_DIR, "wikidata", f"{qid}_{tag}.json")


def _cache_get(qid, props):
    path = _cache_path(qid, props)
    try:
        if time.time() - os.path.getmtime(path) > CACHE_DAYS * 86400:
            return None
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _cache_put(qid, props, entity):
    path = _cache_path(qid, props)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(entity, f)
    except OSError:
        pass  # the cache is only an optimisation


def _get(url, params, retries=5):
    """
    GET with retries. Wikidata/Wikipedia answer 429 (too many requests) or 503
    when busy; wait as long as their Retry-After header asks (or 1, 2, 4 s).
    """
    for attempt in range(retries):
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code not in (429, 503) or attempt == retries - 1:
            resp.raise_for_status()
            return resp.json()
        try:
            wait = min(float(resp.headers.get("Retry-After", "")), 30.0)
        except ValueError:
            wait = 2.0 ** attempt
        time.sleep(wait)


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def fetch_wikipedia(query, max_chars=3000):
    """
    Search Wikipedia and return the best page as
    {"title", "extract", "qid", "lat", "lng"}, or None if nothing was found.
    One request: search + text + Wikidata ID + coordinates.
    """
    params = {
        "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 1,
        "prop": "extracts|pageprops|coordinates", "explaintext": 1, "exlimit": 1,
        "ppprop": "wikibase_item", "format": "json", "formatversion": 2,
    }
    pages = _get(WIKI_API, params).get("query", {}).get("pages", [])
    if not pages:
        return None
    page = pages[0]
    coords = (page.get("coordinates") or [{}])[0]
    return {
        "title": page.get("title"),
        "extract": (page.get("extract") or "")[:max_chars],
        "qid": (page.get("pageprops") or {}).get("wikibase_item"),
        "lat": coords.get("lat"),
        "lng": coords.get("lon"),
    }


def fetch_wikidata_entities(qids, props="labels|aliases|descriptions|claims"):
    """Return {qid: entity JSON} for up to any number of QIDs (50 per request)."""
    out, missing = {}, []
    for q in dict.fromkeys(qids):
        if not q:
            continue
        cached = _cache_get(q, props)
        if cached is not None:
            out[q] = cached
        else:
            missing.append(q)
    for i in range(0, len(missing), 50):
        params = {"action": "wbgetentities", "ids": "|".join(missing[i:i + 50]),
                  "props": props, "languages": "en", "format": "json"}
        entities = _get(WIKIDATA_API, params).get("entities", {})
        for q, e in entities.items():
            if "missing" not in e:
                out[q] = e
                _cache_put(q, props, e)
    return out


def fetch_wikidata_labels(qids):
    """Return {qid: English label}."""
    entities = fetch_wikidata_entities(qids, props="labels")
    return {q: e.get("labels", {}).get("en", {}).get("value") for q, e in entities.items()
            if e.get("labels", {}).get("en")}


# --------------------------------------------------------------- parsing
def entity_label(entity):
    return entity.get("labels", {}).get("en", {}).get("value")


def entity_aliases(entity):
    return [a["value"] for a in entity.get("aliases", {}).get("en", [])]


def entity_description(entity):
    return entity.get("descriptions", {}).get("en", {}).get("value")


def claim_items(entity, prop):
    """(value, number of references) for one property, skipping deprecated statements."""
    items = []
    for claim in entity.get("claims", {}).get(prop, []):
        if claim.get("rank") == "deprecated":
            continue
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if value is not None:
            items.append((value, len(claim.get("references", []))))
    return items


def claim_values(entity, prop):
    return [v for v, _ in claim_items(entity, prop)]


def entity_coordinates(entity):
    for v in claim_values(entity, COORDINATES):
        if isinstance(v, dict) and "latitude" in v:
            return v["latitude"], v["longitude"]
    return None


def inception_year(entity):
    """Year from the inception claim ("+1648-00-00T00:00:00Z" -> 1648), or None."""
    return claim_year(entity, INCEPTION)


def claim_year(entity, prop):
    """Year of the first date value of a property, or None."""
    for v in claim_values(entity, prop):
        time = v.get("time", "") if isinstance(v, dict) else ""
        try:
            sign = -1 if time.startswith("-") else 1
            return sign * int(time[1:].split("-")[0])
        except (ValueError, IndexError):
            continue
    return None


def century_label(year):
    """1648 -> '17th century', -250 -> '3rd century BCE'."""
    if year is None or year == 0:
        return None
    n = (abs(year) - 1) // 100 + 1
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix} century" + (" BCE" if year < 0 else "")


def wikidata_relations(entity):
    """
    Yield (relation, object_type, object_qid, referenced) for the mapped properties.
    referenced is False when the statement cites no source; such statements are
    trusted less (anyone can add them, and errors and vandalism are mostly unreferenced).
    """
    for prop, (relation, obj_type) in WIKIDATA_PROPERTIES.items():
        for v, n_refs in claim_items(entity, prop):
            if isinstance(v, dict) and v.get("id"):
                yield relation, obj_type, v["id"], n_refs > 0


# ---------------------------------------------------------------- embeddings
EMBED_MODEL = os.getenv("KG_EMBED_MODEL", "gemini-embedding-001")
EMBED_DIM = int(os.getenv("KG_EMBED_DIM", "768"))


def embed_texts(texts):
    """
    Gemini embeddings for a list of texts, as lists of floats of unit length
    (cosine similarity = dot product). Each text is cached on disk, so the
    names of graph nodes are embedded only once.
    """
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set")
    out, missing = {}, []
    for t in dict.fromkeys(texts):
        path = os.path.join(CACHE_DIR, "embeddings",
                            f"{EMBED_MODEL}_{EMBED_DIM}_{hashlib.sha1(t.encode()).hexdigest()}.json")
        try:
            with open(path) as f:
                out[t] = json.load(f)
        except (OSError, ValueError):
            missing.append((t, path))
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{EMBED_MODEL}:batchEmbedContents"
    for i in range(0, len(missing), 100):
        batch = missing[i:i + 100]
        resp = requests.post(url, params={"key": api_key}, timeout=TIMEOUT, json={"requests": [
            {"model": f"models/{EMBED_MODEL}", "content": {"parts": [{"text": t}]},
             "taskType": "SEMANTIC_SIMILARITY", "outputDimensionality": EMBED_DIM}
            for t, _ in batch]})
        resp.raise_for_status()
        for (t, path), emb in zip(batch, resp.json()["embeddings"]):
            v = emb["values"]
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out[t] = [x / norm for x in v]  # shortened embeddings must be re-normalized
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    json.dump(out[t], f)
            except OSError:
                pass
    return [out[t] for t in texts]
