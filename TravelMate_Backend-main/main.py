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
from kg import KGBuilder, build_context, graph_to_json, get_kg_store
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

# ----------------------------------------------------------------Add Selected key to places object----------------------------------------------------------------------

def add_selected_key_to_places(places_google_maps, extracted_list):
    """
    Add 'selected' as a key to Google maps generated list of places.
    
    Args:
        places_google_maps (list): List of places from Google Maps
        extracted_list (list): List of selected places
        
    Returns:
        list: Modified places
    """
    modified_places = []
    for place in places_google_maps:
        if place["name"] in extracted_list:
            modified_place = place.copy()
            modified_place["selected"] = True
            modified_places.append(modified_place)
    return modified_places

# ----------------------------------------------------------------Use User Input to filter places----------------------------------------------------------------------

def get_top_k_places(input_data, G):
    """
    Retrieves the top K places based on the user's input data.

    Args:
        input_data (dict): The user's input data containing destination, budget, interests, etc.
        G (nx.MultiDiGraph or None): the city's knowledge graph (see kg/), or None if
            it could not be built
    
    Returns:
        list: A list of modified places recommended for the user.
    """
    # Fetch all places based on the city, country, state.
    places_google_maps = get_maps_places(input_data["destination"], "Most Popular places in ")
    places_ext = [p["name"].replace('"', '') for p in places_google_maps]

    # Facts about these places from the knowledge graph, most confident first,
    # plus the entities several places share (same builder, era, style...)
    results_retrieved, found = build_context(G, places_google_maps)
    print(f"[kg] {found}/{len(places_google_maps)} places found in the knowledge graph, "
          f"{len(results_retrieved)} facts retrieved")
    if not results_retrieved:
        results_retrieved.append("No relationship data could be retrieved from the knowledge graph for the given places.")
    results_retrieved = "\n".join(results_retrieved)

    retriever = f"""You are given a list of places and related details extracted from a Knowledge Graph. Your task is to recommend specific places based on the user's destination, budget, and interests. 
                    Filter the relevant places from the data and return a JSON list containing only the exact names of the places, ensuring that the recommendations align with the user's preferences.

                    USER Data:
                    Total list of places: {places_ext}
                    Source information: {input_data["source"]}
                    Destination: {input_data["destination"]}
                    Departure Date: {input_data["departureDate"]}
                    Return Date: {input_data["returnDate"]}
                    Budget: {input_data["budget"]}
                    Description of the user's interests: {input_data["description"]}

                    Knowledge Graph Data:
                    {results_retrieved}
                    """

    try:
        json_list_of_places = call_gemini_api("You are a travel expert and your task is to recommend specific places based on the user's destination, budget, and interests." + retriever)

        # Handle potential format issues with the API response
        try:
            extracted_list_string = json_list_of_places.strip()
            
            if "```" in json_list_of_places:
                extracted_list_string = json_list_of_places.split("```")[1].strip()
                if extracted_list_string.startswith("json"):
                    extracted_list_string = extracted_list_string[4:].strip()
            else:
                json_pattern = r'\[\s*"[^"]*"(?:\s*,\s*"[^"]*")*\s*\]'
                match = re.search(json_pattern, json_list_of_places)
                if match:
                    extracted_list_string = match.group(0)
            
            extracted_list = json.loads(extracted_list_string)
        except (json.JSONDecodeError, IndexError) as e:
            print(f"Error parsing API response: {str(e)}")
            extracted_list = places_ext  # Fallback to all places if parsing fails

        modified_places = add_selected_key_to_places(places_google_maps, extracted_list)
        return modified_places, G
    except Exception as e:
        print(f"Error calling Gemini API: {str(e)}")
        # Return all Maps places (as full place objects the frontend can show)
        return add_selected_key_to_places(places_google_maps, places_ext), G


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

    places, _ = get_top_k_places(user_data, G)
    return jsonify({"places": places})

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

@app.route("/api/kg/<city>", methods=["GET"])
def kg_graph(city):
    """The city's graph as nodes and edges. ?min_confidence=0.7 hides weaker edges."""
    G = get_kg_store().load_city(city)
    if G is None:
        return jsonify({"error": f"No knowledge graph for {city}"}), 404
    try:
        min_conf = float(request.args.get("min_confidence", 0))
    except ValueError:
        return jsonify({"error": "min_confidence must be a number"}), 400
    return jsonify(graph_to_json(G, min_conf))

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

