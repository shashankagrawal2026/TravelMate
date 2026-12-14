# TravelMate_Backend

Backend written with the help of Flask package integrated with NetworkX and ArangoDb Graph Rags.

# Setting Up

```Either run python main.py OR python3 main.py```

You can also try running Solution.ipynb
# Knowledge graph (`kg/`)

Each destination gets a knowledge graph, built on its first search and stored in ArangoDB
(named graph `TravelMateKG`; in memory if ArangoDB is not running).

| Step | What happens |
|---|---|
| Google Maps | top places of the city (`KG_MAX_PLACES`, default 8) |
| Wikipedia | page text, Wikidata ID and coordinates for each place |
| Entity linking | a page is kept only if it is within 25 km of Google's location, and one Wikidata entity can't belong to two places |
| Wikidata | curated facts: architect, commissioned by, style, heritage status, category, religion, era |
| Gemini | softer facts (themes, activities, events, best time to visit), forced into the schema with JSON-schema output; each fact quotes its evidence and the quote is checked against the text |
| Validation | every fact must fit `kg/schema.py`; people must have been alive when the building was built |
| Fusion | the same fact from several sources becomes one edge; confidence = noisy-OR of the sources |

Start ArangoDB once with Docker, then `docker start travelmate-arango` after a reboot:

```bash
docker run -d --name travelmate-arango -p 127.0.0.1:8529:8529 -e ARANGO_NO_AUTH=1 \
  -v travelmate-arango-data:/var/lib/arangodb3 arangodb:3.12
```

API: `GET /api/kg/cities`, `POST /api/kg/build {"city": "Delhi", "force": true}`,
`GET /api/kg/<city>/report`, `GET /api/kg/<city>?min_confidence=0.7`.

Tests: `venv/bin/pip install pytest && venv/bin/python -m pytest tests -q`.
Quality evaluation (label a sample by hand, then score precision per source):
`venv/bin/python scripts/kg_eval.py sample Delhi --out delhi.csv`, then `... score delhi.csv`.
