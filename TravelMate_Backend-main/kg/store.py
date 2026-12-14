"""
Where city graphs are kept.

ArangoKGStore  - the named graph "TravelMateKG" in ArangoDB:
                   kg_entities   one document per entity (shared between cities)
                   kg_relations  one edge per (subject, relation, object), directed
                   kg_cities     one document per built city, with its build report
                   kg_sessions   one document per recommendation: what was ranked,
                                 and (later) what the user actually chose
MemoryKGStore  - same interface, in this process only (used when ArangoDB is down)

Both return graphs as networkx.MultiDiGraph, so the rest of the code never
needs to know which store is in use.
"""
import hashlib
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone

import networkx as nx

from .resolve import slugify
from .schema import SCHEMA_VERSION


def report_is_complete(report):
    """Did every source work during the build? (Older reports: no errors recorded.)"""
    report = report or {}
    return report.get("complete", not report.get("errors"))


def is_usable(meta):
    """
    Is a stored city graph good enough to use without rebuilding?
    It must have the current schema version. A partial build (some source failed
    while building) is used for KG_PARTIAL_RETRY_MINUTES, then built again.
    """
    if not meta or meta.get("schema_version") != SCHEMA_VERSION:
        return False
    report = meta.get("report") or {}
    if report_is_complete(report):
        return True
    try:
        built = datetime.fromisoformat(report["built_at"])
    except (KeyError, ValueError):
        return False
    retry_after = timedelta(minutes=float(os.getenv("KG_PARTIAL_RETRY_MINUTES", "60")))
    return datetime.now(timezone.utc) - built < retry_after


def _summary(meta):
    report = meta.get("report", {})
    return {"name": meta.get("name"), "built_at": report.get("built_at"),
            "schema_version": meta.get("schema_version"),
            "complete": report_is_complete(report),
            "nodes": report.get("nodes"), "edges": report.get("edges")}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MemoryKGStore:
    kind = "memory"

    def __init__(self):
        self._graphs, self._meta, self._sessions = {}, {}, {}

    # feedback sessions (see ArangoKGStore for the fields)
    def log_session(self, session):
        sid = uuid.uuid4().hex
        self._sessions[sid] = {**session, "_key": sid, "created_at": _now(), "selected": None}
        return sid

    def record_selection(self, session_id, selected_ids):
        if session_id not in self._sessions:
            return False
        self._sessions[session_id].update(selected=list(selected_ids), selected_at=_now())
        return True

    def list_sessions(self):
        return list(self._sessions.values())

    def has_city(self, city):
        return is_usable(self._meta.get(slugify(city)))

    def save_city(self, city, G, report):
        slug = slugify(city)
        self._graphs[slug] = G.copy()
        self._meta[slug] = {"name": city, "schema_version": SCHEMA_VERSION, "report": report}

    def load_city(self, city):
        G = self._graphs.get(slugify(city))
        return G.copy() if G is not None else None

    def city_report(self, city):
        return (self._meta.get(slugify(city)) or {}).get("report")

    def list_cities(self):
        return [_summary(m) for m in self._meta.values()]


class ArangoKGStore:
    kind = "arangodb"
    GRAPH, ENTITIES, RELATIONS, CITIES = "TravelMateKG", "kg_entities", "kg_relations", "kg_cities"
    SESSIONS = "kg_sessions"

    def __init__(self, db):
        self.db = db
        if not db.has_graph(self.GRAPH):
            db.create_graph(self.GRAPH, edge_definitions=[{
                "edge_collection": self.RELATIONS,
                "from_vertex_collections": [self.ENTITIES],
                "to_vertex_collections": [self.ENTITIES],
            }])
        for coll in (self.CITIES, self.SESSIONS):
            if not db.has_collection(coll):
                db.create_collection(coll)

    def _aql(self, query, **bind_vars):
        return list(self.db.aql.execute(query, bind_vars=bind_vars))

    def has_city(self, city):
        return is_usable(self.db.collection(self.CITIES).get(slugify(city)))

    def save_city(self, city, G, report):
        slug = slugify(city)
        # A rebuild replaces this city's part of the graph; parts shared with
        # other cities stay.
        for coll in (self.RELATIONS, self.ENTITIES):
            self._aql(f"FOR d IN {coll} FILTER @c IN d.cities "
                      f"UPDATE d WITH {{cities: REMOVE_VALUE(d.cities, @c)}} IN {coll}", c=slug)
            self._aql(f"FOR d IN {coll} FILTER LENGTH(d.cities) == 0 REMOVE d IN {coll}")

        entities = []
        for key, data in G.nodes(data=True):
            doc = {k: v for k, v in data.items() if v is not None}
            doc.update(_key=key, cities=[slug], aliases=list(data.get("aliases", [])))
            entities.append(doc)
        self._aql(f"""
            FOR d IN @docs
              UPSERT {{_key: d._key}}
              INSERT d
              UPDATE MERGE(d, {{cities: UNION_DISTINCT(OLD.cities, d.cities),
                                aliases: UNION_DISTINCT(OLD.aliases, d.aliases)}})
              IN {self.ENTITIES}""", docs=entities)

        relations = []
        for u, v, data in G.edges(data=True):
            edge_key = hashlib.sha1(f"{u}|{data['relation']}|{v}".encode()).hexdigest()[:24]
            relations.append({**data, "_key": edge_key, "_from": f"{self.ENTITIES}/{u}",
                              "_to": f"{self.ENTITIES}/{v}", "cities": [slug]})
        self._aql(f"""
            FOR d IN @docs
              UPSERT {{_key: d._key}}
              INSERT d
              UPDATE MERGE(d, {{cities: UNION_DISTINCT(OLD.cities, d.cities),
                                sources: UNION_DISTINCT(OLD.sources, d.sources),
                                confidence: MAX([OLD.confidence, d.confidence])}})
              IN {self.RELATIONS}""", docs=relations)

        self.db.collection(self.CITIES).insert(
            {"_key": slug, "name": city, "schema_version": SCHEMA_VERSION, "report": report},
            overwrite=True)

    def load_city(self, city):
        slug = slugify(city)
        meta = self.db.collection(self.CITIES).get(slug)
        if not meta:
            return None
        G = nx.MultiDiGraph(city=meta["name"])
        for doc in self._aql(f"FOR e IN {self.ENTITIES} FILTER @c IN e.cities RETURN e", c=slug):
            G.add_node(doc["_key"], **{k: v for k, v in doc.items() if not k.startswith("_")})
        for doc in self._aql(f"FOR r IN {self.RELATIONS} FILTER @c IN r.cities RETURN r", c=slug):
            u, v = doc["_from"].split("/", 1)[1], doc["_to"].split("/", 1)[1]
            G.add_edge(u, v, key=doc["relation"], **{k: v_ for k, v_ in doc.items() if not k.startswith("_")})
        G.graph["city_key"] = next((n for n, d in G.nodes(data=True)
                                    if d.get("type") == "City"
                                    and slugify(d.get("name")) == slug), None) \
            or next((n for n, d in G.nodes(data=True) if d.get("type") == "City"), None)
        return G

    def city_report(self, city):
        doc = self.db.collection(self.CITIES).get(slugify(city))
        return doc.get("report") if doc else None

    def list_cities(self):
        return [_summary(d) for d in self._aql(f"FOR c IN {self.CITIES} SORT c.name RETURN c")]

    # ------------------------------------------------------ feedback sessions
    def log_session(self, session):
        """
        session: {"city", "description", "seeds", "ranker", "candidates": [{place_id, name,
        rating, in_graph}], "ranking": [place_id best first], "preselected": [place_id]}.
        Returns the session id that the frontend sends back with the user's choice.
        """
        sid = uuid.uuid4().hex
        self.db.collection(self.SESSIONS).insert(
            {**session, "_key": sid, "created_at": _now(), "selected": None})
        return sid

    def record_selection(self, session_id, selected_ids):
        coll = self.db.collection(self.SESSIONS)
        if not coll.has(session_id):
            return False
        coll.update({"_key": session_id, "selected": list(selected_ids), "selected_at": _now()})
        return True

    def list_sessions(self):
        return self._aql(f"FOR s IN {self.SESSIONS} SORT s.created_at RETURN s")


# ------------------------------------------------------------------ factory
_store = None
_memory_store = MemoryKGStore()
_store_lock = threading.Lock()


def get_kg_store():
    """ArangoDB if it is reachable (connection details from .env), otherwise memory."""
    global _store
    with _store_lock:
        if _store is not None:
            return _store
        try:
            from arango import ArangoClient
            db = ArangoClient(hosts=os.getenv("ARANGO_HOST", "http://localhost:8529")).db(
                os.getenv("ARANGO_DB", "_system"),
                username=os.getenv("ARANGO_USERNAME", "root"),
                password=os.getenv("ARANGO_PASSWORD", ""),
                verify=True,
            )
            _store = ArangoKGStore(db)
            print("[kg] Knowledge graph store: ArangoDB")
            return _store
        except Exception as e:
            print(f"[kg] ArangoDB not reachable ({type(e).__name__}); keeping graphs in memory")
            return _memory_store
