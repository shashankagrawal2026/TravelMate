# Import the required modules

import networkx as nx

from arango import ArangoClient

import pandas as pd
import numpy as np
import requests
import urllib.parse
import networkx as nx
import matplotlib.pyplot as plt
from random import randint
import re
import os
import io
from dotenv import load_dotenv
import json
from typing import List, Dict, Any, Optional

from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver
from langchain_openai import ChatOpenAI
from langchain_community.graphs import ArangoGraph
from langchain_community.chains.graph_qa.arangodb import ArangoGraphQAChain
from langchain_core.tools import tool

from flask import Flask, request, jsonify
from flask_cors import CORS
# Load environment variables from .env file
load_dotenv()

# Knowledge graph package (imported after load_dotenv: it reads .env settings)
import threading
import random
from kg import KGBuilder, build_context, graph_to_json, get_kg_store
from kg.interests import match_interests
from kg.recommend import pick_seeds, rank_places
from kg.retrieve import neighborhood
from kg.sources import embed_texts
from kg.store import report_is_complete

# ----------------------------------------------------------------MAPS API----------------------------------------------------------------------

def get_maps_api_key():
    # Use a separate Maps key if given; otherwise fall back to the Gemini key
    return (os.getenv("GOOGLE_MAPS_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()

# Where the browser can load place photos from (see /api/place-photo below)
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:5000")

def get_maps_places(location, search_text="Most Popular places in "):
    """
    Search places with Google "Places API (New)".

    The old Text Search API (maps/api/place/textsearch) is a legacy API that new
    Google Cloud projects can't enable, so we call the new one and convert each
    result to the old field names the frontend uses (place_id, name, ...).
    """
    search_response = requests.post(
        "https://places.googleapis.com/v1/places:searchText",
        headers={
            "X-Goog-Api-Key": get_maps_api_key(),
            "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,"
                                "places.rating,places.userRatingCount,places.location,"
                                "places.photos,places.types",
        },
        json={"textQuery": search_text + location},
        timeout=30,
    )
    if search_response.status_code != 200:
        print(f"Google Maps error: {search_response.status_code} - {search_response.text[:500]}")
        return []

    results = []
    for p in search_response.json().get("places", []):
        place = {
            "place_id": p.get("id"),
            "name": p.get("displayName", {}).get("text", ""),
            "formatted_address": p.get("formattedAddress", ""),
            "rating": p.get("rating"),
            "user_ratings_total": p.get("userRatingCount"),
            "types": p.get("types", []),
            "geometry": {"location": {"lat": p.get("location", {}).get("latitude"),
                                      "lng": p.get("location", {}).get("longitude")}},
        }
        if p.get("photos"):
            photo_name = p["photos"][0]["name"]
            place["photos"] = [{"photo_reference": photo_name}]
            # Full image link served by this backend, so the browser never needs the key
            place["photo_url"] = f"{BACKEND_URL}/api/place-photo?name={urllib.parse.quote(photo_name)}"
        results.append(place)
    return results


# ----------------------------------------------------------------GEMINI API----------------------------------------------------------------------
def call_gemini_api(prompt, user_prompt=None, response_schema=None):
    """
    Call the Gemini API.

    Can be called with one argument (the full prompt) or two arguments
    (a short role/system instruction, then the actual prompt).
    With response_schema, Gemini must answer with JSON that matches that schema
    (used by the knowledge-graph extraction in kg/builder.py).
    """
    if user_prompt is not None:
        prompt = prompt + "\n\n" + user_prompt

    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise ValueError("No Gemini API key provided. Set the GEMINI_API_KEY environment variable")

    # Models are tried in order. If one is overloaded (503), rate-limited (429),
    # retired (404) or too slow, the next one is used. GEMINI_MODEL in .env goes first.
    models = [os.getenv("GEMINI_MODEL"), "gemini-flash-lite-latest", "gemini-flash-latest",
              "gemini-3.5-flash-lite"]
    models = [m for i, m in enumerate(models) if m and m not in models[:i]]

    headers = {
        "Content-Type": "application/json",
    }
    
    params = {
        "key": api_key
    }
    
    data = {
        "contents": [
            {
                "parts": [
                    {
                        "text": prompt
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "topP": 0.8,
            "topK": 40,
            "maxOutputTokens": 8192
        }
    }
    if response_schema is not None:
        data["generationConfig"]["responseMimeType"] = "application/json"
        data["generationConfig"]["responseSchema"] = response_schema
        data["generationConfig"]["temperature"] = 0.0

    response = None
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            response = requests.post(url, headers=headers, params=params, json=data, timeout=120)
        except requests.exceptions.RequestException as e:
            print(f"Gemini model {model} failed ({type(e).__name__}), trying the next one")
            continue
        if response.status_code in (404, 429, 500, 503):
            print(f"Gemini model {model} returned {response.status_code}, trying the next one")
            continue
        break

    if response is None:
        raise Exception("Failed to call Gemini API: no model answered")
    if response.status_code != 200:
        raise Exception(f"Failed to call Gemini API. Received: {response.status_code} {response.reason} - {response.text}")

    response_json = response.json()
    
    # Extract the text from the response (newer models may split it into several
    # parts, and may add "thought" parts that are not part of the answer)
    candidates = response_json.get("candidates") or []
    if candidates:
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if text:
            return text

    return "No response generated."

# ----------------------------------------------------------------Rank places for the user----------------------------------------------------------------------

def gemini_pick_names(input_data, places_google_maps, G):
    """
    Baseline ranker (TravelMate's original method): Gemini reads the place list and
    the graph facts, and returns the names it recommends, best first.
    Returns None if Gemini fails.
    """
    places_ext = [p["name"].replace('"', '') for p in places_google_maps]
    results_retrieved, _ = build_context(G, places_google_maps)
    if not results_retrieved:
        results_retrieved.append("No relationship data could be retrieved from the knowledge graph for the given places.")
    results_retrieved = "\n".join(results_retrieved)

    retriever = f"""You are given a list of places and related details extracted from a Knowledge Graph. Your task is to recommend specific places based on the user's destination, budget, and interests. 
                    Filter the relevant places from the data and return a JSON list containing only the exact names of the places, best first, ensuring that the recommendations align with the user's preferences.

                    USER Data:
                    Total list of places: {places_ext}
                    Source information: {input_data.get("source")}
                    Destination: {input_data["destination"]}
                    Departure Date: {input_data.get("departureDate")}
                    Return Date: {input_data.get("returnDate")}
                    Budget: {input_data.get("budget")}
                    Description of the user's interests: {input_data.get("description")}

                    Knowledge Graph Data:
                    {results_retrieved}
                    """
    try:
        answer = call_gemini_api("You are a travel expert and your task is to recommend specific places based on the user's destination, budget, and interests." + retriever)
    except Exception as e:
        print(f"Error calling Gemini API: {str(e)}")
        return None
    text = answer.strip()
    if "```" in text:
        text = text.split("```")[1].strip().removeprefix("json").strip()
    else:
        match = re.search(r'\[\s*"[^"]*"(?:\s*,\s*"[^"]*")*\s*\]', text)
        if match:
            text = match.group(0)
    try:
        names = json.loads(text)
        return [str(n) for n in names] if isinstance(names, list) else None
    except json.JSONDecodeError as e:
        print(f"Error parsing API response: {str(e)}")
        return None


def reorder_by_names(ranked, names):
    """Put the places Gemini named first (in its order, pre-selected), the rest in Google order."""
    position = {n.strip().lower(): i for i, n in enumerate(names)}
    picked = sorted((p for p in ranked if p["name"].strip().lower() in position),
                    key=lambda p: position[p["name"].strip().lower()])
    picked_ids = {p["place_id"] for p in picked}
    rest = [p for p in ranked if p["place_id"] not in picked_ids]
    rest.sort(key=lambda p: p["_google_order"])
    out = []
    for rank, p in enumerate(picked + rest, start=1):
        out.append({**p, "selected": p["place_id"] in picked_ids,
                    "kg": {**p["kg"], "rank": rank}})
    return out


def get_top_k_places(input_data, G, ranker="ppr"):
    """
    Rank the destination's places for this user.

    ranker "ppr":    Personalized PageRank over the knowledge graph, started from
                     the graph nodes that match the user's interests (kg/recommend.py)
    ranker "gemini": the original method, Gemini picks from the list (baseline)

    Both return every place, best first; the top ones have selected=True, and each
    has kg.explanation (a graph path from the user's interest to the place).

    Returns (places, interest seeds, ranker actually used).
    """
    # Fetch all places based on the city, country, state.
    places_google_maps = get_maps_places(input_data["destination"], "Most Popular places in ")
    for i, p in enumerate(places_google_maps):
        p["_google_order"] = i
    top_k = int(os.getenv("KG_TOP_K", "5"))

    seeds = match_interests(G, input_data.get("description", ""), embed_fn=embed_texts) if G is not None else []
    print(f"[kg] interests -> {[(s['phrase'], s['name'], s['weight'], s['method']) for s in seeds]}")
    ranked = rank_places(G, places_google_maps, seeds, top_k=top_k)

    if ranker == "gemini":
        names = gemini_pick_names(input_data, places_google_maps, G)
        if names:
            ranked = reorder_by_names(ranked, names)
        else:
            ranker = "ppr"   # Gemini failed: fall back to the graph ranking
    for p in ranked:
        p["kg"]["google_rank"] = p.pop("_google_order") + 1   # Google's own position
    return ranked, seeds, ranker


# ------------------------------------------------------ Event Planner ------------------------------------------------------ 

def event_planner(selected_places, user_input):
    """
    Plans a series of events for a group of tourists based on selected places and user input.

    Args:
        selected_places (str): A string containing the list of places selected by the user.
        user_input (str): Additional user input to customize the event plan.
    
    Returns:
        list: A list of event plan dictionaries containing details such as place ID, name, 
              details, timing, famous activities, total duration, recommended transport, 
              and additional notes.

    The function generates a prompt combining the user input and selected places, then uses 
    an AI text generation function to create a detailed event plan. The response is parsed 
    into a list of event plans and returned.
    """

    demo = '''[
                {
                  "place_id": 0,
                  "name": "Burj Khalifa",
                  "details": "The Burj Khalifa is the tallest building in the world and a major attraction. Start your day early to avoid long queues for the observation deck.",
                  "timing": "9:00 AM to 10:30 AM"
                  "Famous Activity": "Photoshoots",
                  "total_duration": "1-2 hours",
                  "recommended_transport": "Taxi",
                  "additional_notes": "Grab a pair of glasses and a camera. Dress nicely and bring water."
                },
                ...
                {
                  "place_id": 4,
                  "name": "Downtown Dubai Park",
                  "details": "Visit another park or green space to enjoy the peaceful environment.",
                  "timing": "1:00 PM to 4:45 PM",
                  "Famous Activity": "Swimming",
                  "total_duration": "4-5 hours",
                  "recommended_transport": "Walking",
                  "additional_notes": "Grab a snack or lunch at Dubai Mall or nearby cafes. Dress comfortably and bring water, especially for outdoor activities."
                } 
              ]'''
    prompt = (user_input + "Plan a series of events that will provide a memorable experience for the group. The group is interested in exploring the places listed below.\n Selected Places:" + selected_places + "\nReturn a smart plan in the form of a 'JSON list of the same structure' containing the events and activities that the group should participate in. Ensure that the plan includes the total number of places to visit, the locations, details, timings, famous activities, total duration, recommended transport, and additional notes." + demo)
              
    response = call_gemini_api("You are an event planner and your task is to plan a series of events for a group of tourists.", prompt)

    # Gemini usually wraps the JSON in ```json ... ```, but not always
    if "```" in response:
        resp = response.split("```")[1].strip()
        if resp.startswith("json"):
            resp = resp[4:].strip()
    else:
        resp = response[response.find("["):response.rfind("]") + 1]
    event_list = json.loads(resp)
    return event_list

# ## MAIN CODE

app = Flask(__name__)
CORS(app)  # Enable CORS for all routes
PLACES_FILE  = "existing_places.json"

# Function to load places from JSON
def load_places():
    with open(PLACES_FILE, "r") as file:
        return json.load(file)

# Function to add a new place and save
def add_place(name):
    places = load_places()
    if({"name": name} not in places):
        places.append({"name": name})

    with open(PLACES_FILE, "w") as file:
        json.dump(places, file, indent=4)

# ------------------------------------------------------ Knowledge graph per city ------------------------------------------------------

_city_locks = {}
_city_locks_guard = threading.Lock()

def _city_lock(city):
    """One lock per city, so two requests never build the same city's graph at once."""
    with _city_locks_guard:
        return _city_locks.setdefault(city.strip().lower(), threading.Lock())

def ensure_city_graph(city, force=False):
    """
    Return (graph, report) for a city, building and saving it first if the store
    doesn't have it yet (or has one from an older schema version, or force=True).
    """
    store = get_kg_store()
    with _city_lock(city):
        if not force and store.has_city(city):
            return store.load_city(city), store.city_report(city)
        max_places = int(os.getenv("KG_MAX_PLACES", "8"))
        builder = KGBuilder(llm=call_gemini_api, places_fn=get_maps_places, max_places=max_places)
        G, report = builder.build(city)
        report["store"] = store.kind
        previous = store.city_report(city)
        if not report["complete"] and report_is_complete(previous) \
                and (previous or {}).get("schema_version") == report["schema_version"]:
            # A source failed (e.g. Gemini overloaded): keep the complete graph we have
            report["saved"] = False
            report["note"] = "Build was partial; the previous complete graph was kept."
            return store.load_city(city), report
        if G.number_of_edges() == 0:   # every source failed: nothing worth saving
            report["saved"] = False
            return G, report
        store.save_city(city, G, report)
        add_place(city)
        report["saved"] = True
        return G, report

# Endpoint to get all places
@app.route("/api/places", methods=["GET"])
def get_places():
    """Cities for the destination dropdown: the saved list plus every city that has a graph."""
    city_names = [place["name"] for place in load_places()]
    try:
        for c in get_kg_store().list_cities():
            if c["name"] and c["name"].lower() not in {n.lower() for n in city_names}:
                city_names.append(c["name"])
    except Exception as e:
        print(f"[kg] could not list cities: {e}")
    return jsonify(city_names)

@app.route('/api/top-places', methods=['POST'])
def top_places():
    """
    REST API endpoint to get top places based on user data
    """
    # Get user data from request
    user_data = request.get_json(silent=True)
    if not user_data or "destination" not in user_data:
        return jsonify({"error": "No user data provided"}), 400

    # Build (or load) the city's knowledge graph. If that fails, places still load.
    try:
        G, _ = ensure_city_graph(user_data["destination"])
    except Exception as e:
        print(f"[kg] knowledge graph step skipped: {type(e).__name__}: {e}")
        G = None

    # KG_RANKER: "ppr" (default), "gemini" (baseline) or "ab" (random per search, for evaluation)
    ranker = os.getenv("KG_RANKER", "ppr").lower()
    if ranker == "ab":
        ranker = random.choice(["ppr", "gemini"])
    places, seeds, ranker = get_top_k_places(user_data, G, ranker=ranker)

    # Remember what was recommended; the frontend sends back what the user chose
    recommendation_id = None
    try:
        recommendation_id = get_kg_store().log_session({
            "city": user_data["destination"],
            "description": user_data.get("description", ""),
            "ranker": ranker,
            "seeds": seeds,
            "candidates": [{"place_id": p["place_id"], "name": p["name"], "rating": p.get("rating"),
                            "in_graph": p["kg"]["in_graph"], "google_rank": p["kg"]["google_rank"]}
                           for p in places],
            "ranking": [p["place_id"] for p in places],
            "preselected": [p["place_id"] for p in places if p["selected"]],
        })
    except Exception as e:
        print(f"[kg] could not log the recommendation: {e}")

    # Return the places
    return jsonify({"places": places, "interests": seeds, "ranker": ranker,
                    "recommendation_id": recommendation_id})

@app.route("/api/feedback", methods=["POST"])
def feedback():
    """The places the user finally chose for a recommendation (used for evaluation)."""
    data = request.get_json(silent=True) or {}
    rec_id = str(data.get("recommendation_id") or "")
    selected = data.get("selected_place_ids")
    if not re.fullmatch(r"[0-9a-f]{32}", rec_id) or not isinstance(selected, list):
        return jsonify({"error": "Need recommendation_id and a list selected_place_ids"}), 400
    if not get_kg_store().record_selection(rec_id, [str(s) for s in selected]):
        return jsonify({"error": "Unknown recommendation_id"}), 404
    return jsonify({"ok": True})

# ------------------------------------------------------ Knowledge graph API ------------------------------------------------------

@app.route("/api/kg/cities", methods=["GET"])
def kg_cities():
    """Every city that has a knowledge graph, with its size and build time."""
    store = get_kg_store()
    return jsonify({"store": store.kind, "cities": store.list_cities()})

@app.route("/api/kg/build", methods=["POST"])
def kg_build():
    """Build (or with "force": true, rebuild) a city's graph. Returns the build report."""
    data = request.get_json(silent=True) or {}
    city = (data.get("city") or "").strip()
    if not city:
        return jsonify({"error": "Missing 'city'"}), 400
    _, report = ensure_city_graph(city, force=bool(data.get("force")))
    return jsonify(report)

@app.route("/api/kg/<city>/report", methods=["GET"])
def kg_report(city):
    """How the city's graph was built: sources, linking, validation and rejections."""
    report = get_kg_store().city_report(city)
    if not report:
        return jsonify({"error": f"No knowledge graph for {city}"}), 404
    return jsonify(report)

@app.route("/api/kg/<city>/recommend", methods=["GET"])
def kg_recommend(city):
    """
    Try the graph ranking without the frontend, over the places already in the graph:
    /api/kg/Delhi/recommend?q=Mughal history and street food
    """
    G = get_kg_store().load_city(city)
    if G is None:
        return jsonify({"error": f"No knowledge graph for {city}"}), 404
    places = [{"place_id": d.get("google_place_id"), "name": d.get("name"), "rating": d.get("rating")}
              for _, d in G.nodes(data=True) if d.get("in_google")]
    seeds = match_interests(G, request.args.get("q", ""), embed_fn=embed_texts)
    ranked = rank_places(G, places, seeds, top_k=int(os.getenv("KG_TOP_K", "5")))
    return jsonify({"interests": seeds,
                    "ranking": [{"name": p["name"], **p["kg"]} for p in ranked]})

@app.route("/api/kg/<city>", methods=["GET"])
def kg_graph(city):
    """The city's graph as nodes and edges. ?min_confidence=0.7 hides weaker edges."""
    G = get_kg_store().load_city(city)
    if G is None:
        return jsonify({"error": f"No knowledge graph for {city}"}), 404
    try:
        min_conf = float(request.args.get("min_confidence", 0))
        depth = min(max(int(request.args.get("depth", 1)), 1), 3)
    except ValueError:
        return jsonify({"error": "min_confidence and depth must be numbers"}), 400
    focus = request.args.get("focus")
    if focus:
        # ?focus=<node id>&depth=1: only the nodes around one node ("expand" in the graph view)
        G = neighborhood(G, focus, depth)
        if G is None:
            return jsonify({"error": f"No node {focus} in the graph"}), 404
    return jsonify(graph_to_json(G, min_conf))

@app.route("/api/kg/<city>/rerank", methods=["POST"])
def kg_rerank(city):
    """
    Re-rank the places while the user builds the trip. The places already picked
    become extra seeds, so places similar to them rise ("you picked two forts,
    here is a third"). Body: {"description", "places": [...], "selected_place_ids": [...]}
    """
    data = request.get_json(silent=True) or {}
    places = data.get("places")
    picked = data.get("selected_place_ids") or []
    if not isinstance(places, list) or not isinstance(picked, list):
        return jsonify({"error": "Need a list 'places' and a list 'selected_place_ids'"}), 400
    G = get_kg_store().load_city(city)
    if G is None:
        return jsonify({"error": f"No knowledge graph for {city}"}), 404
    candidates = [{"place_id": str(p.get("place_id")), "name": str(p.get("name", "")),
                   "rating": p.get("rating")} for p in places if isinstance(p, dict)]
    seeds = match_interests(G, str(data.get("description") or ""), embed_fn=embed_texts)
    seeds += pick_seeds(G, candidates, set(map(str, picked)))
    ranked = rank_places(G, candidates, seeds, top_k=int(os.getenv("KG_TOP_K", "5")))
    return jsonify({"interests": seeds,
                    "ranking": [{"place_id": p["place_id"], "name": p["name"], **p["kg"]} for p in ranked]})

@app.route("/api/place-photo", methods=["GET"])
def place_photo():
    """Fetch a place photo from Google (Places API New) so the API key stays on the server."""
    name = request.args.get("name", "")
    if not re.fullmatch(r"places/[^/]+/photos/[^/]+", name):
        return jsonify({"error": "Invalid photo name"}), 400
    resp = requests.get(
        f"https://places.googleapis.com/v1/{name}/media",
        params={"maxWidthPx": 400, "key": get_maps_api_key()},
        timeout=30,
    )
    if resp.status_code != 200:
        return jsonify({"error": "Photo not available"}), resp.status_code
    return resp.content, 200, {"Content-Type": resp.headers.get("Content-Type", "image/jpeg"),
                               "Cache-Control": "public, max-age=86400"}

@app.route("/api/event-planner", methods=["POST"])
def api_event_planner():
    """Handle event planner requests"""
    data = request.get_json()
    
    if not data:
        return jsonify({"error": "No data provided"}), 400
    
    selected_places = data.get("selectedPlaces", "")
    user_input = data.get("userInput", "")
    
    if not selected_places or not user_input:
        return jsonify({"error": "Missing required parameters: selectedPlaces or userInput"}), 400
    
    try:
        print(selected_places)
        print(user_input)
        result = event_planner(selected_places, user_input)
        print(result)
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    port = 5000
    print(f"Starting Flask server on port {port}")
    app.run(debug=True, port=port, host='0.0.0.0')

