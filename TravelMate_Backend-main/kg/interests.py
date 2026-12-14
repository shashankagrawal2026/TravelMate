"""
Turning the user's free-text interests into graph nodes ("seeds").

"Mughal history, forts and street food" is split into phrases, and each phrase
is matched to nodes of the city graph in two ways:

  lexical    shared words after normalization ("forts" ~ "fort"). Works offline.
  embedding  Gemini embedding similarity, which also finds related words
             ("food" ~ "Mughlai cuisine"). Used when the embedding API answers.

A node's seed weight (0..1) says how well it matches; the ranking in
kg/recommend.py starts its random walks from these seeds.
"""
import os
import re

from .resolve import normalize_name
from .schema import PLACE_TYPES

# Node types that can stand for an interest. City is left out: every place is in it.
SEED_TYPES = {"Attraction", "Location", "Person", "Era", "ArchitecturalStyle", "Category",
              "HeritageDesignation", "Religion", "Activity", "Theme", "Cuisine", "Event",
              "VisitTime"}

# How a node is described to the embedding model ("fort, a kind of place")
TYPE_PHRASE = {
    "Attraction": "a tourist attraction", "Location": "an area", "Person": "a person",
    "Era": "a historical period", "ArchitecturalStyle": "an architectural style",
    "Category": "a kind of place", "HeritageDesignation": "a heritage status",
    "Religion": "a religion", "Activity": "an activity", "Theme": "a theme",
    "Cuisine": "a cuisine", "Event": "an event", "VisitTime": "a time to visit",
}

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with", "i", "we", "my",
    "our", "me", "us", "like", "love", "enjoy", "want", "interested", "interest", "into", "some",
    "visit", "visiting", "see", "seeing", "place", "places", "thing", "things", "trip", "travel",
    "lot", "lots", "really", "very", "also", "is", "are", "be", "would", "please", "good", "nice",
    "great", "best", "famous", "popular", "spot", "spots", "around", "explore", "exploring",
}

# Embedding similarity: below LOW nothing matches, at HIGH a match counts fully.
# Measured on gemini-embedding-001 (768 dims): related pairs score 0.83-0.94,
# unrelated pairs 0.75-0.81.
EMBED_THRESHOLD = float(os.getenv("KG_EMBED_THRESHOLD", "0.83"))
EMBED_LOW, EMBED_HIGH = 0.80, 0.90
EMBED_MARGIN = 0.05      # keep matches within this distance of the phrase's best match
MAX_SEEDS_PER_PHRASE = 3


def stem(word):
    """Very small stemmer, enough for travel words: forts->fort, churches->church."""
    if word.endswith(("ss", "us", "is")):   # class, campus, oasis are not plurals
        return word
    for suffix, repl in (("ies", "y"), ("ches", "ch"), ("shes", "sh"), ("ses", "s"), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)] + repl
    return word


def content_words(text):
    return [stem(w) for w in normalize_name(text).split() if w not in STOPWORDS]


def split_phrases(text):
    """'Mughal history, forts and street food' -> ['Mughal history', 'forts', 'street food']"""
    parts = re.split(r"[,;/\n.!?]|\band\b|\bor\b|&|\+", text or "", flags=re.IGNORECASE)
    phrases = []
    for p in parts:
        words = content_words(p)
        if words:
            phrases.append(" ".join(normalize_name(p).split()[:8]))
    return list(dict.fromkeys(phrases))


def node_text(data):
    return f"{data.get('name', '')}, {TYPE_PHRASE.get(data.get('type'), 'a thing')}"


def lexical_score(phrase_words, data):
    """Share of the phrase's words found in the node's name or aliases (0..1)."""
    if not phrase_words:
        return 0.0
    best = 0.0
    for name in [data.get("name"), *data.get("aliases", [])]:
        node_words = set(content_words(name))
        if not node_words:
            continue
        overlap = sum(1 for w in phrase_words if w in node_words)
        score = overlap / len(phrase_words)
        if score == 1.0 and len(node_words) == len(set(phrase_words)):
            score = 1.0           # exact match
        elif overlap:
            score *= 0.9          # partial: "history" in "Mughal history"
            if data.get("type") in PLACE_TYPES:
                score *= 0.5      # "forts" ~ "Red Fort": a hint, not the user naming the place
        best = max(best, score)
    return best


def match_interests(G, text, embed_fn=None, log=print):
    """
    Return the seeds as a list of dicts, best first:
      {"node", "name", "type", "weight", "phrase", "method"}
    embed_fn(texts) -> list of unit vectors; if None or it fails, lexical only.
    """
    phrases = split_phrases(text)
    candidates = [(n, d) for n, d in G.nodes(data=True) if d.get("type") in SEED_TYPES]
    if not phrases or not candidates:
        return []

    vectors = None
    if embed_fn is not None:
        try:
            # With several phrases, each is embedded together with the whole sentence:
            # "architecture" in "Mughal history and architecture" means Mughal architecture.
            queries = [p if len(phrases) == 1 else f"{p} (context: {text.strip()})" for p in phrases]
            vecs = embed_fn(queries + [node_text(d) for _, d in candidates])
            vectors = (vecs[: len(phrases)], vecs[len(phrases):])
        except Exception as e:  # the ranking still works with lexical matches
            log(f"[kg] embeddings unavailable ({type(e).__name__}); using word matching only")

    seeds = {}
    for pi, phrase in enumerate(phrases):
        words = content_words(phrase)
        cosines = {}
        if vectors is not None:
            cosines = {node: sum(a * b for a, b in zip(vectors[0][pi], vectors[1][ci]))
                       for ci, (node, _) in enumerate(candidates)}
        best_cos = max(cosines.values(), default=0)
        scored = {}   # node -> (weight, method)
        for node, data in candidates:
            lex = lexical_score(words, data)
            if node in cosines:
                cos = cosines[node]
                emb = min(1.0, max(0.0, (cos - EMBED_LOW) / (EMBED_HIGH - EMBED_LOW)))
                if lex == 1.0:
                    scored[node] = (1.0, "lexical")                 # exact name match
                elif lex > 0:
                    # a shared word, re-weighted by meaning: "architecture" ~
                    # "expressionist architecture" only counts if the meaning fits too
                    scored[node] = (round(lex * emb, 3), "lexical+embedding")
                if cos >= EMBED_THRESHOLD and cos >= best_cos - EMBED_MARGIN \
                        and emb > scored.get(node, (0, ""))[0]:
                    scored[node] = (round(emb, 3), "embedding")
            elif lex > 0:
                scored[node] = (lex, "lexical")
        scored = {n: v for n, v in scored.items() if v[0] > 0}
        top = sorted(scored.items(), key=lambda kv: -kv[1][0])[:MAX_SEEDS_PER_PHRASE]
        for node, (weight, method) in top:
            if weight > seeds.get(node, {}).get("weight", 0):
                d = G.nodes[node]
                seeds[node] = {"node": node, "name": d.get("name"), "type": d.get("type"),
                               "weight": round(weight, 3), "phrase": phrase, "method": method}
    return sorted(seeds.values(), key=lambda s: -s["weight"])
