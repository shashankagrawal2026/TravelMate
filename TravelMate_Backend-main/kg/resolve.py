"""
Entity resolution: deciding when two names mean the same thing.

The same place reaches us under different names: Google says "Humayun’s Tomb",
Wikipedia "Humayun's Tomb", Wikidata adds the alias "Tomb of Humayun", and the
LLM may write "humayun tomb". The resolver gives each real-world entity one key:

1. If it has a Wikidata ID, the key is "wd_<QID>". Two mentions with the same
   QID are always the same entity.
2. Otherwise names are compared after normalization (accents, apostrophes,
   punctuation, case and a leading "the" removed), against every known alias.
3. If there is no exact match, a fuzzy match (similarity >= 0.92) is accepted,
   but only between entities of compatible types.
"""
import hashlib
import re
import unicodedata
from difflib import SequenceMatcher

from .schema import PLACE_TYPES


def normalize_name(name):
    """'The Humayun’s Tomb!' -> 'humayuns tomb'."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    s = re.sub(r"['`]", "", s)               # "humayun's" -> "humayuns"
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    s = re.sub(r"^the ", "", s)
    return s


def slugify(name, max_len=60):
    """A string that is safe to use as an ArangoDB document key."""
    slug = normalize_name(name).replace(" ", "_") or "unnamed"
    if len(slug) > max_len:
        digest = hashlib.sha1(slug.encode()).hexdigest()[:8]
        slug = slug[:max_len] + "_" + digest
    return slug


def entity_key(name, etype, qid=None):
    if qid:
        return f"wd_{qid}"
    return f"{etype.lower()}_{slugify(name)}"


def types_compatible(a, b):
    return a == b or (a in PLACE_TYPES and b in PLACE_TYPES)


class EntityResolver:
    """Collects entities and their aliases, and resolves new mentions to them."""

    def __init__(self, fuzzy_threshold=0.92):
        self.fuzzy_threshold = fuzzy_threshold
        self.entities = {}   # key -> entity dict
        self._index = {}     # normalized alias -> set of keys
        self.stats = {"exact_matches": 0, "fuzzy_matches": 0, "qid_matches": 0, "created": 0}

    # ---------------------------------------------------------------- lookup
    def _pick(self, keys, etype):
        keys = sorted(keys)  # deterministic
        if etype is None:
            return keys[0] if keys else None
        for k in keys:
            if self.entities[k]["type"] == etype:
                return k
        for k in keys:
            if types_compatible(self.entities[k]["type"], etype):
                return k
        return None

    def find(self, name, etype=None, fuzzy=True):
        """Return the key of a known entity with this name, or None."""
        norm = normalize_name(name)
        if not norm:
            return None
        key = self._pick(self._index.get(norm, ()), etype)
        if key:
            self.stats["exact_matches"] += 1
            return key
        if not fuzzy or len(norm) < 5:
            return None
        best_key, best_score = None, 0.0
        for alias, keys in self._index.items():
            # cheap length filter before the (slower) similarity ratio
            if abs(len(alias) - len(norm)) > max(3, len(norm) // 5):
                continue
            score = SequenceMatcher(None, norm, alias).ratio()
            if score >= self.fuzzy_threshold and score > best_score:
                candidate = self._pick(keys, etype)
                if candidate:
                    best_key, best_score = candidate, score
        if best_key:
            self.stats["fuzzy_matches"] += 1
        return best_key

    # ------------------------------------------------------------------- add
    def add(self, name, etype, qid=None, aliases=(), **props):
        """
        Register a mention and return its entity key.

        If the mention matches a known entity, that entity is updated (new
        aliases and properties are merged in) instead of a duplicate being made.
        """
        name = str(name).strip()
        key = None
        if qid and f"wd_{qid}" in self.entities:
            key = f"wd_{qid}"
            self.stats["qid_matches"] += 1
        elif not qid:
            key = self.find(name, etype)

        if key is None:
            key = entity_key(name, etype, qid)
            if key in self.entities:          # same slug, different spelling
                self.stats["exact_matches"] += 1
            else:
                self.entities[key] = {"key": key, "name": name, "type": etype,
                                      "qid": qid, "aliases": set()}
                self.stats["created"] += 1

        entity = self.entities[key]
        for alias in (name, *aliases):
            if alias:
                entity["aliases"].add(str(alias).strip())
                self._index.setdefault(normalize_name(alias), set()).add(key)
        for k, v in props.items():
            if v not in (None, "", [], {}) and entity.get(k) in (None, "", [], {}):
                entity[k] = v
        return key
