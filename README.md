<div align="center">

<img src="TravelMate_Frontend-main/public/images/logo_main.png" alt="TravelMate" width="260"/>

### Your personal travel guide, with recommendations from a knowledge graph you can explore

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://python.org)
[![Flask](https://img.shields.io/badge/Flask-API-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![ArangoDB](https://img.shields.io/badge/ArangoDB-3.12-DDE072?logo=arangodb&logoColor=black)](https://arangodb.com)
[![Gemini](https://img.shields.io/badge/Google-Gemini-8E75B2?logo=googlegemini&logoColor=white)](https://ai.google.dev)
[![Wikidata](https://img.shields.io/badge/Wikidata-linked-006699?logo=wikidata&logoColor=white)](https://www.wikidata.org)
[![Tests](https://img.shields.io/badge/tests-69%20passing-2ea44f)](#tests)
[![UI](https://img.shields.io/badge/UI-glass%20%2B%20dark%20mode-7c3aed)](#glass-ui)

<br/>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-dark.jpg">
  <img alt="TravelMate home page" src="docs/screenshots/home-light.jpg" width="900">
</picture>

<sub>👆 This picture follows your GitHub theme. Switch GitHub to dark mode and it changes too.</sub>

**[Quick start](#quick-start)** ·
**[Tour](#tour)** ·
**[What's new](#whats-new)** ·
**[How it works](#how-it-works)** ·
**[Setup](#setup)** ·
**[API](#api)** ·
**[Tests](#tests)** ·
**[Troubleshooting](#troubleshooting)**

</div>

---

## ✨ What is TravelMate?

You tell TravelMate where you are going and what you like, for example *"Mughal history and street food"*.
It then:

1. **Builds a knowledge graph** of the city, using Google Maps, Wikipedia, Wikidata and Gemini.
   The graph holds places, the people who built them, styles, heritage status, themes and so on.
   Every fact keeps its source and a confidence score.
2. **Ranks the places** with *Personalized PageRank* over that graph, starting from your interests.
3. **Explains every recommendation**, e.g. *"Red Fort was commissioned by Shah Jahan"*.
4. **Re-ranks live** while you pick places: pick Qutb Minar and Mehrauli Archaeological Park rises,
   because it is *near Qutb Minar*.
5. **Plans your days** with Gemini: visiting order, timings, transport and tips.

All of it comes in an Apple-style **glass UI** with **dark mode**.

---

<a name="quick-start"></a>
## ⚡ Quick start

> [!IMPORTANT]
> You need **Python 3.12**, **Node.js 18+**, **Docker**, and two API keys: **Google Maps** (Places API *New*) and **Gemini**.
> [Where do I get them?](#api-keys)

```bash
# 1. Database (first time only; after a reboot use: docker start travelmate-arango)
docker run -d --name travelmate-arango -p 127.0.0.1:8529:8529 -e ARANGO_NO_AUTH=1 \
  -v travelmate-arango-data:/var/lib/arangodb3 arangodb:3.12

# 2. Backend  (terminal 1)
cd TravelMate_Backend-main
python3 -m venv venv && venv/bin/pip install -r requirements.txt
printf 'GEMINI_API_KEY=your-gemini-key\nGOOGLE_MAPS_API_KEY=your-maps-key\n' > .env
venv/bin/python main.py                       # -> http://localhost:5000

# 3. Frontend (terminal 2)
cd TravelMate_Frontend-main
npm install
npm start                                     # -> http://localhost:3000
```

Then open **http://localhost:3000**, type a city (try **Delhi**) and your interests, and press
<kbd>Recommend places →</kbd>.

> [!TIP]
> The **first** search for a new city builds its knowledge graph, which takes about 1–2 minutes.
> After that, the city loads in about 2 seconds.

<details>
<summary><b>✅ Checklist: is everything running?</b> (click to open)</summary>

<br/>

- [ ] `docker ps` shows `travelmate-arango` as **Up**
- [ ] The backend terminal prints `Knowledge graph store: ArangoDB` and `Running on http://127.0.0.1:5000`
- [ ] `curl http://localhost:5000/api/places` returns a list of cities
- [ ] `curl http://localhost:5000/api/kg/cities` returns `"store": "arangodb"`
- [ ] http://localhost:3000 shows the glass home page

If one of these fails, see [Troubleshooting](#troubleshooting).

</details>

---

<a name="tour"></a>
## 🧭 A tour of the app

<table>
<tr>
<td width="50%" valign="top">

### 1 · Tell us about your trip
Where you start, where you're going, dates, budget and your interests, written in plain words.
The destination box suggests cities that already have a graph. You can also type any new city.

</td>
<td width="50%"><img src="docs/screenshots/home-light.jpg" alt="Home page"/></td>
</tr>
<tr>
<td valign="top">

### 2 · Pick places, with reasons
- Every card says **why** it was recommended (the green box).
- The best matches start **already in your trip**.
- **Suggested next** updates every time you add or remove a place.
- The floating bar counts your picks and takes you to the planner.

</td>
<td><img src="docs/screenshots/places-light.jpg" alt="Place selection with live suggestions"/></td>
</tr>
<tr>
<td valign="top">

### 3 · Explore the knowledge graph
Switch from **Cards** to **Knowledge graph**:

| Mark | Meaning |
|---|---|
| 🔵 circle | a place (bigger = better fit) |
| 🟧 square | a person or historical period |
| 🔷 diamond | a feature: style, heritage, theme… |
| solid ring | in your trip |
| dashed ring | suggested next |
| ★ | one of your interests |
| dashed line | uncertain fact (AI only, no quote) |

Hover over a place to light up **why** it's recommended. Click any node to see its facts,
with confidence, sources and evidence quotes.

</td>
<td><img src="docs/screenshots/knowledge-graph.jpg" alt="Interactive knowledge graph"/></td>
</tr>
<tr>
<td valign="top">

### 4 · Details at a glance
Rating, tags, the reasoning path, a map (OpenStreetMap, no key needed) and an
**Open in Google Maps** link. Close it with <kbd>Esc</kbd> or by clicking outside.

</td>
<td><img src="docs/screenshots/details-popup.jpg" alt="Details popup"/></td>
</tr>
<tr>
<td valign="top">

### 5 · Your itinerary
Gemini plans the stops in order, with timing, duration, transport, a signature activity and
practical notes, all shown on a timeline.

</td>
<td><img src="docs/screenshots/itinerary-light.jpg" alt="Itinerary timeline"/></td>
</tr>
</table>

<details>
<summary><b>🌙 See the dark-mode versions</b></summary>

<br/>

| Home | Places | Itinerary |
|---|---|---|
| ![Home, dark](docs/screenshots/home-dark.jpg) | ![Places, dark](docs/screenshots/places-dark.jpg) | ![Itinerary, dark](docs/screenshots/itinerary-dark.jpg) |

Toggle it with the switch in the top-right corner. Your choice is remembered.
On a first visit the site follows your computer's light/dark setting.

</details>

---

<a name="whats-new"></a>
## 🆕 What's new

| Area | Before | Now |
|---|---|---|
| **Data store** | Neo4j / ArangoDB cloud, hard-coded | Local **ArangoDB 3.12** in Docker (named graph `TravelMateKG`), with an automatic in-memory fallback |
| **Knowledge graph** | Gemini-generated triples, unchecked | **Phase 1**: typed ontology (14 node types, 18 relations), entity linking to Wikidata, evidence-checked LLM facts, confidence fusion, time-consistency checks |
| **Recommendations** | Gemini picks names | **Phase 2**: interest matching (words + embeddings), **Personalized PageRank**, path explanations, A/B ranker switch, offline evaluation |
| **Interaction** | Static cards | **Phase 3**: live re-ranking as you pick, "Suggested next", an interactive graph view |
| **Google APIs** | Legacy Places API (disabled on new keys) | **Places API (New)** with a backend photo proxy, so no key is needed in the browser |
| **Maps popup** | Broken without a frontend key | OpenStreetMap embed + **Open in Google Maps** link; Google embed used if a key is set |
| **UI** | Photo background, mixed styles | **Glass UI**: aurora background, frosted panels, one shared header, working **dark mode**, motion that respects "reduce motion" |
| **Reliability** | One failing source broke a build | Retries + backoff for Wikidata, Gemini model fallback, partial builds never overwrite a good graph |
| **Quality** | No tests | **69 tests** (`pytest`) + an evaluation script (precision@k, MRR, nDCG) |

<details>
<summary><b>🐛 Bugs fixed along the way</b></summary>

<br/>

- `.env` keys containing spaces or dots couldn't be read: renamed to `GOOGLE_MAPS_API_KEY`.
- "No places found": the database was unreachable. Now there's a local Docker database plus an in-memory fallback.
- Google "legacy API not enabled": moved to Places API (New).
- Gemini *503 overloaded*: the backend now tries several models in turn.
- Wikidata *429 rate limit*: retries with backoff, plus a 7-day disk cache (`.kg_cache/`).
- Wikidata vandalism, e.g. Goethe listed as commissioner of Humayun's Tomb: rejected by reference-aware
  confidence and a *was this person alive?* check.
- `/api/kg/agra` returned 404: a place whose Wikipedia search returned the city's own page crashed the build. Fixed, with a test.
- Itinerary photos used the legacy API: they now use the backend photo proxy.
- "API key is invalid" in the Details map: the map now works with no key.
- The itinerary never showed the **Activity** field (a field-name mismatch).

</details>

---

<a name="how-it-works"></a>
## 🧠 How it works

### Architecture

```mermaid
flowchart LR
    subgraph Browser["🖥️ React app :3000"]
        H[Home form] --> P[Place selector<br/>cards · graph view]
        P --> I[Itinerary timeline]
    end

    subgraph API["🐍 Flask API :5000"]
        TP["/api/top-places"]
        RR["/api/kg/:city/rerank"]
        KG["/api/kg/:city"]
        EP["/api/event-planner"]
        PH["/api/place-photo"]
    end

    subgraph Engine["kg/ package"]
        B[Builder<br/>link · validate · fuse]
        R[Recommender<br/>interests · PPR · paths]
    end

    DB[(ArangoDB<br/>TravelMateKG)]

    GM[[Google Places API New]]
    WP[[Wikipedia]]
    WD[[Wikidata]]
    GE[[Gemini]]

    H -- search --> TP
    P -- each pick --> RR
    P -- graph view --> KG
    P -- photos --> PH
    I --> EP

    TP --> B
    TP --> R
    RR --> R
    B --> DB
    R --> DB
    KG --> DB
    B --> GM
    B --> WP
    B --> WD
    B --> GE
    EP --> GE
    PH --> GM
```

### What happens when you press "Recommend places"

```mermaid
sequenceDiagram
    autonumber
    participant U as You
    participant F as React app
    participant A as Flask API
    participant G as Graph store
    participant S as Google, Wikipedia, Wikidata, Gemini

    U->>F: Delhi + "Mughal history and street food"
    F->>A: POST /api/top-places
    A->>G: graph for Delhi?
    alt first search for this city
        A->>S: places, pages, facts, extraction
        A->>A: link, validate, fuse
        A->>G: save graph (complete = true)
    end
    A->>A: match interests, Personalized PageRank, explain
    A-->>F: ranked places + reasons + recommendation_id
    U->>F: picks a place
    F->>A: POST /api/kg/Delhi/rerank (400 ms after the last click)
    A-->>F: new ranking, "Similar to your pick ..."
    U->>F: Plan my itinerary
    F->>A: POST /api/feedback, then POST /api/event-planner
    A-->>F: day plan
```

### Building the knowledge graph

```mermaid
flowchart TD
    A[Google Maps<br/>top 8 places] --> B[Wikipedia<br/>page · Wikidata ID · coordinates]
    B --> C{Entity linking}
    C -- "within 25 km, best name match" --> D[Wikidata facts<br/>architect · commissioned by · style<br/>heritage · religion · era]
    C -- "too far, duplicate or city page" --> X[keep the place,<br/>drop the link]
    B --> E[Gemini extraction<br/>JSON-schema output + evidence quote]
    D --> V{Validation}
    E --> V
    V -- "fits the ontology, person alive,<br/>quote found in the text" --> F[Fusion<br/>one edge per fact,<br/>noisy-OR confidence]
    V -- "fails a check" --> R[rejected,<br/>counted in the report]
    F --> S[(ArangoDB)]
```

<details>
<summary><b>📚 The ontology: 14 node types and 18 relations</b></summary>

<br/>

**Node types:** City · Attraction · Location · Person · Era · ArchitecturalStyle · Category ·
HeritageDesignation · Religion · Activity · Theme · Cuisine · Event · VisitTime

**Relations:** `LOCATED_IN` `PART_OF` `NEAR` `INSTANCE_OF` `DESIGNED_BY` `COMMISSIONED_BY`
`BUILT_IN_ERA` `HAS_STYLE` `HAS_HERITAGE_STATUS` `ASSOCIATED_WITH_RELIGION` `ASSOCIATED_WITH`
`HOSTS_EVENT` `OFFERS_ACTIVITY` `KNOWN_FOR` `INFLUENCED` `BEST_VISITED` `RULED_DURING` `MEMBER_OF_ERA`

Each relation has an allowed domain and range (see `TravelMate_Backend-main/kg/schema.py`). For example,
`DESIGNED_BY` must go from an Attraction to a Person. Facts that don't fit are rejected.

```mermaid
graph LR
    A((Attraction)) -- COMMISSIONED_BY --> P[Person]
    A -- HAS_STYLE --> S{{ArchitecturalStyle}}
    A -- HAS_HERITAGE_STATUS --> H{{HeritageDesignation}}
    A -- BUILT_IN_ERA --> E[Era]
    A -- KNOWN_FOR --> T{{Theme}}
    A -- NEAR --> A2((Attraction))
    A -- LOCATED_IN --> C((City))
    P -- RULED_DURING --> E
```

</details>

<details>
<summary><b>📐 The maths (for the curious)</b></summary>

<br/>

**Confidence fusion (noisy-OR).** Each provider has a prior reliability $c_s$:
Google 0.99 · Wikidata 0.95 · Wikidata without a reference 0.70 · Gemini with a verified quote 0.75 · Gemini alone 0.45.
A fact stated by several independent providers gets

$$\text{conf} = 1 - \prod_{s \in \text{providers}} (1 - c_s)$$

So a fact from both Wikidata and Gemini gets $1 - 0.05 \cdot 0.55 \approx 0.97$.

**Personalized PageRank.** Your interests become the restart distribution $p$. Each phrase
gets an equal share, split among the graph nodes it matched. Places you pick are added as extra seeds
with weight `KG_PICK_WEIGHT`. Edges are weighted by confidence. We iterate

$$r \leftarrow (1-\alpha)\,p + \alpha\, W^\top r, \qquad \alpha = 0.5$$

until it converges. The City node is left out, because it links every place and would flatten the scores.

**Explanations.** For each place, the shortest path from one of your interest nodes, where every edge costs

$$\text{cost}(e) = -\log(\text{conf}_e) + 0.3$$

The path has at most 3 hops and never passes through another attraction. That is why the reasons read like
*"Safdarjung Tomb has the architectural style Mughal architecture"*.

</details>

---

<a name="glass-ui"></a>
## 🎨 The glass UI

| Element | How it's built |
|---|---|
| **Aurora background** | five blurred radial gradients (lavender, peach, sky, mint, blush) that drift slowly |
| **Glass panels** | `backdrop-filter: blur(26px) saturate(180%)` + a translucent fill + a bright top edge + a soft shadow |
| **Accent** | indigo → violet gradient `#4f46e5 → #9333ea` (white text on it passes WCAG AA) |
| **Type** | Apple system font stack (`-apple-system`, SF Pro, Inter…) |
| **Dark mode** | the same components; only the tokens change (`html[data-theme="dark"]`) |
| **Accessibility** | focus rings, `aria` labels, <kbd>Esc</kbd> closes popups, "reduce motion" respected, opaque fallback if the browser has no blur |

<details>
<summary><b>🖌️ Change the look in one place</b></summary>

<br/>

Every colour, radius and material is a CSS variable in
[`TravelMate_Frontend-main/src/theme.css`](TravelMate_Frontend-main/src/theme.css):

```css
:root {
  --accent-gradient: linear-gradient(135deg, #4f46e5 0%, #7c3aed 55%, #9333ea 100%);
  --glass: rgba(255, 255, 255, 0.52);          /* panel fill */
  --glass-blur: blur(26px) saturate(180%);     /* the frosted effect */
  --aurora-1: rgba(167, 139, 250, 0.55);       /* background colours */
  --radius-xl: 28px;
}
html[data-theme="dark"] { /* the same names, dark values */ }
```

Ready-made classes: `.glass`, `.btn-accent`, `.btn-glass`, `.glass-field`, `.loading-panel`.

</details>

---

<a name="setup"></a>
## 🛠️ Full setup, step by step

<details open>
<summary><b>Step 0 · Prerequisites</b></summary>

<br/>

| Tool | Version | Check with |
|---|---|---|
| Python | 3.12 | `python3 --version` |
| Node.js | 18 or newer | `node --version` |
| Docker | any recent | `docker --version` |
| Git | any | `git --version` |

</details>

<a name="api-keys"></a>
<details>
<summary><b>Step 1 · Get the API keys</b></summary>

<br/>

| Key | Where | Enable these APIs |
|---|---|---|
| `GOOGLE_MAPS_API_KEY` | [Google Cloud Console](https://console.cloud.google.com/apis/credentials) → Create credentials → API key | **Places API (New)** |
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/apikey) | (works out of the box) |
| `REACT_APP_MAPS_API_KEY` *(optional)* | Same console. Better: a **second** key restricted to your website | **Maps Embed API** (only for Google's own map in the popup) |

> [!WARNING]
> Never commit `.env` files. Both are already in `.gitignore`.
> A key in the frontend is visible to every visitor, so restrict it to *Maps Embed API* and `http://localhost:3000/*`.

</details>

<details>
<summary><b>Step 2 · Start the database (ArangoDB)</b></summary>

<br/>

```bash
docker run -d --name travelmate-arango -p 127.0.0.1:8529:8529 -e ARANGO_NO_AUTH=1 \
  -v travelmate-arango-data:/var/lib/arangodb3 arangodb:3.12
```

- After a reboot: `docker start travelmate-arango`
- Web UI: http://localhost:8529 → database `_system` → graph **TravelMateKG**
- Collections: `kg_entities`, `kg_relations`, `kg_cities`, `kg_sessions`

> [!NOTE]
> If ArangoDB isn't running, the backend still works with an **in-memory** store, but graphs are lost
> when the server restarts. The log says which store is in use.

</details>

<details>
<summary><b>Step 3 · Backend</b></summary>

<br/>

```bash
cd TravelMate_Backend-main
python3 -m venv venv
venv/bin/pip install -r requirements.txt       # Windows: venv\Scripts\pip install -r requirements.txt
```

Create `TravelMate_Backend-main/.env`:

```env
GEMINI_API_KEY=your-gemini-key
GOOGLE_MAPS_API_KEY=your-maps-key
```

Run it:

```bash
venv/bin/python main.py                        # Windows: venv\Scripts\python main.py
```

You should see `Knowledge graph store: ArangoDB` and `Running on http://127.0.0.1:5000`.
Debug mode reloads the server automatically when you edit a `.py` file.

</details>

<details>
<summary><b>Step 4 · Frontend</b></summary>

<br/>

```bash
cd TravelMate_Frontend-main
npm install
npm start                                      # opens http://localhost:3000
```

Optional, for Google's own map in the Details popup: create `TravelMate_Frontend-main/.env`
with `REACT_APP_MAPS_API_KEY=...`, then restart `npm start`.

Production build: `npm run build` → static files in `build/`.

</details>

<details>
<summary><b>Step 5 · Pre-build city graphs (optional, saves waiting later)</b></summary>

<br/>

```bash
for city in Delhi Agra Varanasi Jaipur; do
  curl -s -X POST localhost:5000/api/kg/build -H 'Content-Type: application/json' \
       -d "{\"city\": \"$city\"}" | python3 -c "import json,sys; r=json.load(sys.stdin); print(r['city'], r['nodes'], 'nodes', r['edges'], 'edges, complete:', r['complete'])"
done
```

</details>

<details>
<summary><b>⚙️ All settings (backend <code>.env</code>)</b></summary>

<br/>

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` | — **required** | Gemini for extraction, embeddings and itineraries |
| `GOOGLE_MAPS_API_KEY` | — **required** | Places API (New): search + photos |
| `GEMINI_MODEL` | *(fallback list)* | try this model first |
| `ARANGO_HOST` | `http://localhost:8529` | database address |
| `ARANGO_DB` / `ARANGO_USERNAME` / `ARANGO_PASSWORD` | `_system` / `root` / *(empty)* | database login |
| `BACKEND_URL` | `http://localhost:5000` | used to build photo-proxy links |
| `KG_MAX_PLACES` | `8` | places per city graph |
| `KG_RANKER` | `ppr` | `ppr` (graph), `gemini` (baseline) or `ab` (random per search, for experiments) |
| `KG_TOP_K` | `5` | places pre-selected for you |
| `KG_PPR_ALPHA` | `0.5` | PageRank continuation probability |
| `KG_PICK_WEIGHT` | `0.7` | how strongly your picks pull similar places up |
| `KG_EMBED_THRESHOLD` | `0.83` | how similar an interest must be to match a node |
| `KG_EMBED_MODEL` / `KG_EMBED_DIM` | `gemini-embedding-001` / `768` | embedding model and size |
| `KG_CACHE_DAYS` | `7` | how long Wikidata answers are cached |
| `KG_PARTIAL_RETRY_MINUTES` | `60` | when to retry a city whose last build was partial |
| `WIKIPEDIA_API_URL` | `https://en.wikipedia.org/w/api.php` | Wikipedia endpoint |

</details>

---

<a name="api"></a>
## 📡 API reference

All endpoints are on `http://localhost:5000`. Click an endpoint to see an example.

<details>
<summary><code>POST /api/top-places</code>: ranked places for a trip</summary>

```bash
curl -s -X POST localhost:5000/api/top-places -H 'Content-Type: application/json' \
  -d '{"destination": "Delhi", "description": "Mughal history and street food"}'
```

Returns `{places, interests, ranker, recommendation_id}`. Each place has
`kg: {score, rank, in_graph, google_rank, explanation}`, and the best `KG_TOP_K` have `selected: 1`.

</details>

<details>
<summary><code>POST /api/kg/&lt;city&gt;/rerank</code>: live re-ranking from your picks</summary>

```bash
curl -s -X POST localhost:5000/api/kg/Delhi/rerank -H 'Content-Type: application/json' -d '{
  "description": "Mughal history",
  "places": [{"place_id": "<id 1>", "name": "Qutb Minar"},
             {"place_id": "<id 2>", "name": "Mehrauli Archaeological Park"}],
  "selected_place_ids": ["<id 1>"]
}'
```

Returns `{interests, ranking: [{place_id, name, score, rank, in_graph, explanation}]}`.
Explanations from a pick read *"Similar to your pick "Qutb Minar": …"*.

</details>

<details>
<summary><code>GET /api/kg/&lt;city&gt;/recommend?q=…</code>: try the ranking from the terminal</summary>

```bash
curl -s "localhost:5000/api/kg/Delhi/recommend?q=Mughal%20history" | python3 -m json.tool | head -40
```

```json
{
  "name": "Humayun's Tomb", "rank": 1, "score": 1.0, "in_graph": true,
  "explanation": {
    "text": "Matches your interest \"mughal history\": Humayun's Tomb is known for Mughal history.",
    "path": [{ "from": "Humayun's Tomb", "label": "is known for", "to": "Mughal history",
               "confidence": 0.45, "sources": ["gemini"] }]
  }
}
```

</details>

<details>
<summary><code>GET /api/kg/&lt;city&gt;</code>: the graph (nodes and edges)</summary>

| Query | Example | Meaning |
|---|---|---|
| `min_confidence` | `0.7` | hide weaker facts |
| `focus` | `wd_Q45957` | only the neighbourhood of this node |
| `depth` | `1`–`3` | how many hops around `focus` |

```bash
curl -s "localhost:5000/api/kg/Delhi?min_confidence=0.7" | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d['nodes']), 'nodes', len(d['edges']), 'edges')"
```

</details>

<details>
<summary><code>GET /api/kg/&lt;city&gt;/report</code>: how a graph was built</summary>

Shows the node and edge counts by type and source, the linking results (verified / duplicate / too far / city page),
rejected facts and why, corroborated edges, errors and build time.

```bash
curl -s localhost:5000/api/kg/Delhi/report | python3 -m json.tool | head -30
```

</details>

<details>
<summary><code>GET /api/kg/cities</code> · <code>POST /api/kg/build</code>: list or (re)build graphs</summary>

```bash
curl -s localhost:5000/api/kg/cities
curl -s -X POST localhost:5000/api/kg/build -H 'Content-Type: application/json' -d '{"city": "Agra", "force": true}'
```

A partial rebuild (e.g. Gemini overloaded) **never** replaces a complete graph.

</details>

<details>
<summary>Other endpoints: <code>/api/places</code> · <code>/api/feedback</code> · <code>/api/place-photo</code> · <code>/api/event-planner</code></summary>

<br/>

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/places` | GET | cities for the destination box (saved list + every city with a graph) |
| `/api/feedback` | POST | `{recommendation_id, selected_place_ids}`: the final choice, used for evaluation |
| `/api/place-photo?name=…` | GET | photo proxy, so the browser never needs a Google key |
| `/api/event-planner` | POST | `{selectedPlaces, userInput}` → a Gemini day plan |

</details>

---

<a name="tests"></a>
## 🧪 Tests and evaluation

```bash
cd TravelMate_Backend-main
venv/bin/python -m pytest tests -q            # 69 passed
venv/bin/pyflakes kg scripts tests             # lint
```

<details>
<summary><b>📊 Measure graph quality and ranking quality</b></summary>

<br/>

**Fact precision.** Label a sample by hand, then score it per source:

```bash
venv/bin/python scripts/kg_eval.py sample Delhi --n 60 --out delhi_sample.csv
# open the CSV, write 1 (true) or 0 (false) in the "correct" column
venv/bin/python scripts/kg_eval.py score delhi_sample.csv
venv/bin/python scripts/kg_eval.py report Delhi       # build statistics
```

**Ranking quality** against what users actually picked (logged by `/api/feedback`):

```bash
venv/bin/python scripts/kg_eval.py rank --k 5
```

This reports precision@k, recall@k, MRR and nDCG@k for the graph ranker, next to *Google order*,
*Google rating* and *random* baselines. Set `KG_RANKER=ab` to collect data for both rankers.

</details>

---

## 🗂️ Project structure

<details>
<summary><b>Show the tree</b></summary>

```
TravelMate/
├── README.md                     ← you are here
├── docs/screenshots/             images used in this README
├── TravelMate_Backend-main/      Flask API
│   ├── main.py                   routes, Google/Gemini calls, ranking glue
│   ├── kg/                       the knowledge-graph engine
│   │   ├── schema.py             ontology: node types, relations, validation
│   │   ├── sources.py            Wikipedia · Wikidata · embeddings (cached, with retries)
│   │   ├── resolve.py            entity resolution (aliases, fuzzy names, Wikidata IDs)
│   │   ├── builder.py            build pipeline: link → validate → fuse
│   │   ├── store.py              ArangoDB store + in-memory fallback
│   │   ├── interests.py          free text → graph nodes
│   │   ├── recommend.py          Personalized PageRank + explanations + picks
│   │   └── retrieve.py           subgraphs, JSON export, LLM context
│   ├── scripts/kg_eval.py        evaluation commands
│   ├── tests/                    pytest suite (69 tests)
│   ├── requirements.txt
│   └── README.md                 backend technical notes
└── TravelMate_Frontend-main/     React app
    ├── public/index.html         applies the saved theme before the first paint
    └── src/
        ├── theme.css             🎨 glass design system + dark mode
        ├── index.js · App.js     routes: / · /place-selector · /event-planner
        └── Components/
            ├── header/           shared glass navbar + dark-mode switch
            ├── homePage/ textBox/ flexCards/    trip form + inspiration cards
            ├── placeSelector/    cards, suggestions, trip bar, details popup
            ├── knowledgeGraph/   interactive force-directed graph
            ├── card/ modal/      place card, glass popup
            └── eventPlanner/ eventCards/        itinerary timeline
```

</details>

---

<a name="troubleshooting"></a>
## 🩺 Troubleshooting

<details>
<summary><b>"No places found"</b></summary>

<br/>

Check that the backend is running (`curl localhost:5000/api/places`) and look at its terminal.
Usually one of the keys is missing from `TravelMate_Backend-main/.env`, or **Places API (New)** isn't enabled for the Maps key.

</details>

<details>
<summary><b><code>/api/kg/&lt;city&gt;</code> returns 404</b></summary>

<br/>

That city has no graph yet. It's built on the first search, or build it now with
`POST /api/kg/build {"city": "..."}`. If the build fails, `GET /api/kg/<city>/report` and the backend log show why.

</details>

<details>
<summary><b>The backend log says <code>Knowledge graph store: memory</code></b></summary>

<br/>

ArangoDB isn't reachable. Run `docker start travelmate-arango`, then restart the backend.

</details>

<details>
<summary><b>Gemini "503 overloaded" or "429"</b></summary>

<br/>

The backend already tries several models in turn. If every model fails, the build is marked **partial**,
the previous complete graph is kept, and the city is retried after `KG_PARTIAL_RETRY_MINUTES`.

</details>

<details>
<summary><b>The first search for a city is slow</b></summary>

<br/>

That's expected: it calls four services and verifies the facts (about 60–100 s for 8 places).
Later searches read from ArangoDB. Pre-build cities with Step 5 of the [setup](#setup).

</details>

<details>
<summary><b>The map in the Details popup</b></summary>

<br/>

With no `REACT_APP_MAPS_API_KEY`, it shows OpenStreetMap. That is intended, and it needs no key.
For Google's map, enable **Maps Embed API**, add the key to `TravelMate_Frontend-main/.env` and restart `npm start`.

</details>

<details>
<summary><b>Port 3000 or 5000 already in use</b></summary>

<br/>

```bash
ss -ltnp | grep -E ':3000|:5000'      # see which program uses it
PORT=3001 npm start                   # run the frontend on another port
```

</details>

---

## 🧰 Tech stack

| Layer | Tools |
|---|---|
| Frontend | React 18 · React Router 7 · react-force-graph-2d · d3-force · react-datepicker · Bootstrap 5 · custom glass CSS |
| Backend | Python 3.12 · Flask · Flask-CORS · NetworkX · nx-arangodb (python-arango) · python-dotenv |
| Knowledge | Google Places API (New) · Wikipedia · Wikidata · Gemini (extraction, embeddings, planning) |
| Storage | ArangoDB 3.12 (Docker) · in-memory fallback · on-disk Wikidata cache |
| Quality | pytest · pyflakes · ESLint · `kg_eval.py` |

---

<div align="center">

**Built with ❤️ for travelers by travelers**

<sub>Backend technical notes: <a href="TravelMate_Backend-main/README.md">TravelMate_Backend-main/README.md</a></sub>

</div>
