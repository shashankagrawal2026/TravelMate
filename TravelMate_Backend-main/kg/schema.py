"""
The knowledge-graph schema (ontology).

Every node has one of NODE_TYPES. Every edge has one of RELATIONS, and each
relation says which node types may be its subject and its object. Triples that
break these rules are rejected before they reach the graph, whoever produced
them (Wikidata or the LLM).
"""
from dataclasses import dataclass

# Bump this when the schema or the build pipeline changes in a way that makes
# older stored graphs out of date. Cities built with an older version are rebuilt.
SCHEMA_VERSION = 1

NODE_TYPES = (
    "City",                 # the destination the user searched for
    "Attraction",           # a place a tourist can visit (fort, temple, market, park...)
    "Location",             # a district / neighbourhood / region
    "Person",               # ruler, architect, saint, founder...
    "Era",                  # "Mughal Empire", "17th century"
    "ArchitecturalStyle",   # "Indo-Islamic architecture"
    "Category",             # what kind of place it is: "fort", "mausoleum", "mosque"
    "HeritageDesignation",  # "UNESCO World Heritage Site"
    "Religion",
    "Activity",             # "photography", "boat ride", "light and sound show"
    "Theme",                # "Mughal history", "street food", "nightlife"
    "Cuisine",
    "Event",                # festivals, historic events
    "VisitTime",            # "early morning", "winter", "sunset"
)

# Node types that are physical places (used for entity resolution: an
# "Attraction" and a "Location" with the same name may be the same thing).
PLACE_TYPES = frozenset({"Attraction", "Location"})


@dataclass(frozen=True)
class RelationSpec:
    subjects: frozenset
    objects: frozenset
    description: str


def _r(subjects, objects, description):
    return RelationSpec(frozenset(subjects), frozenset(objects), description)


RELATIONS = {
    "LOCATED_IN":               _r({"Attraction", "Location"}, {"City", "Location"}, "is located in"),
    "PART_OF":                  _r({"Attraction"}, {"Attraction", "Location"}, "is part of"),
    "NEAR":                     _r({"Attraction"}, {"Attraction"}, "is near"),
    "INSTANCE_OF":              _r({"Attraction"}, {"Category"}, "is a"),
    "DESIGNED_BY":              _r({"Attraction"}, {"Person"}, "was designed by"),
    "COMMISSIONED_BY":          _r({"Attraction"}, {"Person"}, "was commissioned or founded by"),
    "BUILT_IN_ERA":             _r({"Attraction"}, {"Era"}, "was built in"),
    "HAS_STYLE":                _r({"Attraction"}, {"ArchitecturalStyle"}, "has the architectural style"),
    "HAS_HERITAGE_STATUS":      _r({"Attraction"}, {"HeritageDesignation"}, "has heritage status"),
    "ASSOCIATED_WITH_RELIGION": _r({"Attraction"}, {"Religion"}, "is associated with the religion"),
    "ASSOCIATED_WITH":          _r({"Attraction", "Location"}, {"Person", "Event"}, "is associated with"),
    "HOSTS_EVENT":              _r({"Attraction", "Location", "City"}, {"Event"}, "hosts"),
    "OFFERS_ACTIVITY":          _r({"Attraction", "Location"}, {"Activity"}, "offers the activity"),
    "KNOWN_FOR":                _r({"Attraction", "Location", "City"}, {"Theme", "Cuisine"}, "is known for"),
    "INFLUENCED":               _r({"Attraction"}, {"Attraction"}, "influenced"),
    "BEST_VISITED":             _r({"Attraction"}, {"VisitTime"}, "is best visited in"),
    "RULED_DURING":             _r({"Person"}, {"Era"}, "lived or ruled during"),
    "MEMBER_OF_ERA":            _r({"ArchitecturalStyle"}, {"Era"}, "comes from"),
}


def validate_triple(subject_type, relation, object_type):
    """
    Check one triple against the schema.

    Returns (True, "") when it is allowed, or (False, reason) when it is not.
    The reason is a short code, so rejections can be counted in the build report.
    """
    if relation not in RELATIONS:
        return False, "unknown_relation"
    if subject_type not in NODE_TYPES or object_type not in NODE_TYPES:
        return False, "unknown_type"
    spec = RELATIONS[relation]
    if subject_type not in spec.subjects:
        return False, "bad_subject_type"
    if object_type not in spec.objects:
        return False, "bad_object_type"
    return True, ""


def describe_schema():
    """The schema as text, for the LLM extraction prompt."""
    lines = []
    for name, spec in RELATIONS.items():
        lines.append(f"- {name}: ({' | '.join(sorted(spec.subjects))}) {spec.description} "
                     f"({' | '.join(sorted(spec.objects))})")
    return "\n".join(lines)
