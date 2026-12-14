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

## Recommendations (Phase 2)

The place search ranks places with the graph instead of asking Gemini:

1. **Interests -> graph nodes** (`kg/interests.py`): the description ("Mughal history and street
   food") is split into phrases; each is matched to nodes by shared words and by Gemini
   embedding similarity (each phrase embedded with the whole sentence as context).
2. **Personalized PageRank** (`kg/recommend.py`): random walks that restart at the matched
   nodes, following edges in proportion to their confidence. Each phrase gets one share of the
   restarts, split among its matches. The City node is left out (it links every place).
3. **Explanations**: for each place, the strongest path from an interest to it, never through
   another attraction, e.g. *Red Fort was commissioned or founded by Shah Jahan*. Only places
   with an explanation are pre-selected.

`/api/top-places` returns every place, best first, each with `kg: {score, rank, explanation,
in_graph, google_rank}`, plus `interests` and a `recommendation_id`. The frontend sends the
final choice to `POST /api/feedback`. Try the ranking without the frontend:
`GET /api/kg/Delhi/recommend?q=Mughal history`.

Settings (`.env`): `KG_RANKER` = `ppr` (default), `gemini` (the original method, as a baseline)
or `ab` (random per search, to compare the two); `KG_TOP_K` (pre-selected places, default 5);
`KG_PPR_ALPHA` (default 0.5); `KG_EMBED_THRESHOLD` (default 0.83).

Evaluate against users' real choices: `venv/bin/python scripts/kg_eval.py rank --k 5`
(precision@k, recall@k, MRR, nDCG@k, next to Google-order, rating and random baselines).

Tests: `venv/bin/pip install -r requirements.txt && venv/bin/python -m pytest tests -q`.
Quality evaluation (label a sample by hand, then score precision per source):
`venv/bin/python scripts/kg_eval.py sample Delhi --out delhi.csv`, then `... score delhi.csv`.

## Interactive graph and live re-ranking (Phase 3)

On the place-selection page, switch between **Cards** and **Knowledge graph**.

- **Graph view** (`TravelMate_Frontend-main/src/Components/knowledgeGraph/`, built with
  `react-force-graph-2d`). Blue circles are places, orange squares are people and periods,
  and aqua diamonds are features (style, heritage status, theme, ...). A bigger place fits
  the user better. A solid dark ring means the place is in the trip, a dashed ring means it
  is suggested next, and ★ marks the user's interests. A dashed line is a fact that only the
  AI stated, without a checked quote. Hover over a place to highlight *why* it is recommended.
  Click any node to see all its facts (confidence, source, evidence quote) and to add that
  node's neighbours to the view. Use "Hide uncertain facts" and "Show the whole graph" to filter.
- **Live re-ranking**: each time the user adds or removes a place, the frontend calls
  `POST /api/kg/<city>/rerank` with `{description, places, selected_place_ids}`. The chosen
  places become extra restart nodes for the Personalized PageRank (method `picked`, weight
  `KG_PICK_WEIGHT`, default 0.7). Places similar to the picks rise, and the explanation says
  so, e.g. *Similar to your pick "Qutb Minar": Mehrauli Archaeological Park is near Qutb Minar*.
  The top 3 places not yet picked are shown as "Suggested next", in both views.
- **Subgraph API**: `GET /api/kg/<city>?min_confidence=0.5&focus=<node id>&depth=1` returns
  the whole graph or the neighbourhood of one node (`depth` 1–3).
