import React, { useState, useEffect, useMemo } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import Card from "../card/Card";
import "./PlaceSelector.css";
import Modal from "../modal/Modal";
import KnowledgeGraph from "../knowledgeGraph/KnowledgeGraph";
import Header from "../header/Header";

let API_KEY = process.env.REACT_APP_MAPS_API_KEY;

// Map shown in the Details popup.
// With REACT_APP_MAPS_API_KEY set (and "Maps Embed API" enabled for it): Google's map.
// Without a key: an OpenStreetMap map with a pin, which needs no key.
const mapEmbedUrl = (place) => {
    const query = encodeURIComponent(`${place.name}, ${place.formatted_address || ""}`);
    if (API_KEY) {
        return `https://www.google.com/maps/embed/v1/place?key=${API_KEY}&q=${query}`;
    }
    const loc = (place.geometry && place.geometry.location) || {};
    if (loc.lat == null || loc.lng == null) {
        return `https://www.openstreetmap.org/export/embed.html?layer=mapnik&query=${query}`;
    }
    const d = 0.006;   // about 600 m around the place
    const bbox = [loc.lng - d, loc.lat - d, loc.lng + d, loc.lat + d].join(",");
    return `https://www.openstreetmap.org/export/embed.html?bbox=${bbox}&layer=mapnik&marker=${loc.lat},${loc.lng}`;
};

// A normal Google Maps link (no key needed), opening the exact place when we have its id
const googleMapsLink = (place) => {
    const query = encodeURIComponent(`${place.name}, ${place.formatted_address || ""}`);
    const id = place.place_id ? `&query_place_id=${encodeURIComponent(place.place_id)}` : "";
    return `https://www.google.com/maps/search/?api=1&query=${query}${id}`;
};
const PlaceSelector = () => {
    const navigate = useNavigate();
    const location = useLocation();
    const { userData } = location.state || {};
    const [selectedPlacesIds, setSelectedPlacesIds] = useState([]);
    const [places, setPlaces] = useState([]); 
    const [isLoading, setIsLoading] = useState(true);
    const [isModalOpen, setIsModalOpen] = useState(false);
    const [modalContent, setModalContent] = useState(null);
    // From the knowledge graph: how the user's interests were understood, and an id
    // to send back with the final choice (used to evaluate the recommendations)
    const [interests, setInterests] = useState([]);
    const [recommendationId, setRecommendationId] = useState(null);
    // "cards" or "graph", and the live ranking that follows the user's picks
    const [view, setView] = useState("cards");
    const [live, setLive] = useState(null);   // {byId: {place_id: kg}, interests}
    console.log("places selected", selectedPlacesIds)
    // Function to fetch places from REST API
    useEffect(() => {
        const fetchPlaces = async (userData) => {
            try {
                const response = await fetch('http://localhost:5000/api/top-places', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify(userData),
                });

                if (!response.ok) {
                    throw new Error(`HTTP error! Status: ${response.status}`);
                }

                const data = await response.json();
                const fetchedPlaces = data.places || [];
                setPlaces(fetchedPlaces);
                setInterests(data.interests || []);
                setRecommendationId(data.recommendation_id || null);
                console.log("Places fetched:", fetchedPlaces);
                // Set the selected places based on the 'selected' property of places
                const initialSelectedPlacesIds = fetchedPlaces
                    .filter(place => place.selected == 1)
                    .map(place => place.place_id);
                setSelectedPlacesIds(initialSelectedPlacesIds);

                console.log("Places fetched:", fetchedPlaces);
                setIsLoading(false);
            }
            catch (error) {
                console.error("Error fetching places:", error);
                setIsLoading(false);
            }
        };
        
        fetchPlaces(userData);
    }, [userData]);

    // Re-rank while the user builds the trip: places similar to the picks rise.
    // Waits 400 ms after the last click, and ignores answers to older requests.
    useEffect(() => {
        if (isLoading || places.length === 0 || !userData) return undefined;
        const controller = new AbortController();
        const timer = setTimeout(() => {
            fetch(`http://localhost:5000/api/kg/${encodeURIComponent(userData.destination)}/rerank`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                signal: controller.signal,
                body: JSON.stringify({
                    description: userData.description || "",
                    selected_place_ids: selectedPlacesIds,
                    places: places.map((p) => ({ place_id: p.place_id, name: p.name, rating: p.rating })),
                }),
            })
                .then((r) => (r.ok ? r.json() : null))
                .then((data) => {
                    if (!data) return;
                    const byId = {};
                    data.ranking.forEach((r) => { byId[r.place_id] = r; });
                    setLive({ byId, interests: data.interests });
                })
                .catch((error) => {
                    if (error.name !== "AbortError") console.error("Could not re-rank:", error);
                });
        }, 400);
        return () => { clearTimeout(timer); controller.abort(); };
        // places only changes order/flags here, not membership, so ids are enough
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selectedPlacesIds, isLoading, userData]);

    // Places with the newest ranking (for the graph view and suggestions)
    const livePlaces = useMemo(() => places.map((p) => (
        live && live.byId[p.place_id] ? { ...p, kg: { ...p.kg, ...live.byId[p.place_id] } } : p
    )), [places, live]);

    // Up to 3 places not yet in the trip, best first, that the graph can explain
    const suggestions = useMemo(() => {
        if (!live || selectedPlacesIds.length === 0) return [];
        return livePlaces
            .filter((p) => !selectedPlacesIds.includes(p.place_id) && p.kg && p.kg.explanation)
            .sort((a, b) => a.kg.rank - b.kg.rank)
            .slice(0, 3);
    }, [live, livePlaces, selectedPlacesIds]);

    // Handle selecting/deselecting places
    const handleSelectPlace = (id) => {
        // Update places array to toggle the selected property
        setPlaces(prevPlaces =>
            prevPlaces.map(place =>
                place.place_id == id 
                    ? { ...place, selected: place.selected == 1 ? 0 : 1 } 
                    : place
            )
        );
    
        // Update selectedPlacesIds array
        setSelectedPlacesIds(prev =>
            prev.includes(id) 
                ? prev.filter(placeId => placeId != id) 
                : [...prev, id]
        );
    };
    
    const handleItineraryPlannerClick = () => {
        if (selectedPlacesIds.length === 0) {
            alert("Choose at least 1 place to visit!");
            return;
        }
        
        // Tell the backend which places were finally chosen (doesn't block navigation)
        if (recommendationId) {
            fetch("http://localhost:5000/api/feedback", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ recommendation_id: recommendationId, selected_place_ids: selectedPlacesIds }),
            }).catch((error) => console.error("Could not send feedback:", error));
        }

        navigate("/event-planner", { 
            state: { 
                selectedPlacesIds: selectedPlacesIds, 
                places: places, 
                userData: userData 
            } 
        });
        console.log("Selected places:", selectedPlacesIds);
    };

    const openModal = (place) => {
        setModalContent(place);
        setIsModalOpen(true);
    };

    const closeModal = () => {
        setIsModalOpen(false);
        setModalContent(null);
    };

    return (
        <>
            <Header />
            <main className="page places-page">
                {isLoading ? (
                    <div className="loading-panel glass" role="status">
                        <div className="loading-orb" aria-hidden="true" />
                        <p>Finding the best places{userData && userData.destination ? ` in ${userData.destination}` : ""}…<br />
                            <small>A new city can take a few minutes while its knowledge graph is built.</small></p>
                    </div>
                ) : (
                    <>
                    <h1 className="page-title">
                        Places in <span className="text-gradient">{userData && userData.destination}</span>
                    </h1>
                    <p className="page-subtitle">Pick the places you'd love to visit. We re-rank the rest as you go.</p>
                    <div className="kg-controls glass">
                    <div className="view-switch" role="tablist" aria-label="How to show the places">
                        <button type="button" role="tab" aria-selected={view === "cards"}
                            className={view === "cards" ? "active" : ""} onClick={() => setView("cards")}>
                            Cards
                        </button>
                        <button type="button" role="tab" aria-selected={view === "graph"}
                            className={view === "graph" ? "active" : ""} onClick={() => setView("graph")}>
                            Knowledge graph
                        </button>
                    </div>
                    {interests.length > 0 && (
                        <p className="interests-line">
                            Your interests, as found in our travel knowledge graph:{" "}
                            <b>{interests.map((s) => s.name).join(", ")}</b>
                        </p>
                    )}
                    </div>
                    {suggestions.length > 0 && (
                        <div className="suggestions glass" aria-live="polite">
                            <p className="suggestions-title">Suggested next, based on your picks and interests</p>
                            <ul>
                                {suggestions.map((p) => (
                                    <li key={p.place_id}>
                                        <button type="button" className="btn-glass" onClick={() => handleSelectPlace(p.place_id)}>＋ Add</button>
                                        <b>{p.name}</b>
                                        <span>{p.kg.explanation.text}</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                    {view === "graph" ? (
                        <KnowledgeGraph
                            city={userData.destination}
                            places={livePlaces}
                            selectedIds={selectedPlacesIds}
                            interests={(live && live.interests) || interests}
                            suggestedIds={suggestions.map((p) => p.place_id)}
                            onTogglePlace={handleSelectPlace}
                        />
                    ) : (
                    <div className="card-container">
                        {places.length === 0 ? (
                            <p className="empty-state glass">No places found.</p>
                        ) : (
                            places.map((place) => {
                                let photoReference = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRq7tDgp_TYwdGlzX5KjF8KTQzJh8zQp6ow2g&s";
                                try {
                                    if (place.photos) {
                                        photoReference = place.photos[0]['photo_reference'];
                                    }
                                } catch (error) {
                                    console.error("Error parsing photo data:", error);
                                }
                                return (
                                <Card
                                    key={place.place_id}
                                    title={place.name}
                                    description={place.formatted_address}
                                    rating={place.rating}
                                    reason={place.kg && place.kg.explanation ? place.kg.explanation.text : null}
                                    onDetails={() => openModal(place)}
                                    image={place.photo_url ? place.photo_url : place.photos ? `https://maps.googleapis.com/maps/api/place/photo?maxwidth=400&photoreference=${photoReference}&key=${API_KEY}` : "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRq7tDgp_TYwdGlzX5KjF8KTQzJh8zQp6ow2g&s"}
                                    isSelected={place.selected == 1}
                                    onSelect={() => handleSelectPlace(place.place_id)}
                                />
                            )})
                        )}
                    </div>
                    )}
                    </>
                )}

                <Modal isOpen={isModalOpen} onClose={closeModal}>
                    {modalContent && (
                        <div>
                            <h2>{modalContent.name}</h2>
                            <p>{modalContent.formatted_address}</p>
                            <p className="modal-rating">
                                <span className="star" aria-hidden="true">★</span> <b>{modalContent.rating}</b>/5
                                <span className="muted"> · {modalContent.user_ratings_total} reviews</span>
                            </p>
                            <div className="tag-list">
                                {(modalContent.types || [])
                                    .filter((t) => !["point_of_interest", "establishment"].includes(t))
                                    .map((t) => <span key={t} className="tag">{t.replace(/_/g, " ")}</span>)}
                            </div>
                            {modalContent.kg && modalContent.kg.explanation && (
                                <div className="why-details">
                                    <p><b>Why we recommend it</b> (interest: "{modalContent.kg.explanation.interest}")</p>
                                    <ul>
                                        {modalContent.kg.explanation.path.map((fact, i) => (
                                            <li key={i}>
                                                {fact.from} <i>{fact.label}</i> {fact.to}
                                                {" "}(confidence {Math.round(fact.confidence * 100)}%, from {fact.sources.join(" + ")})
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}

                            <iframe
                                title={`Map of ${modalContent.name}`}
                                frameBorder="0"
                                referrerPolicy="no-referrer-when-downgrade"
                                src={mapEmbedUrl(modalContent)}
                                allowFullScreen>
                            </iframe>
                            <p className="map-link">
                                <a href={googleMapsLink(modalContent)} target="_blank" rel="noopener noreferrer">
                                    Open in Google Maps
                                </a>
                            </p>
                        </div>
                    )}
                </Modal>

                {!isLoading && (
                    <div className="trip-bar glass" role="region" aria-label="Your trip">
                        <span className="trip-count">
                            <b>{selectedPlacesIds.length}</b> {selectedPlacesIds.length === 1 ? "place" : "places"} in your trip
                        </span>
                        <button
                            type="button"
                            className="btn-accent"
                            onClick={handleItineraryPlannerClick}
                            disabled={selectedPlacesIds.length < 1}
                        >
                            Plan my itinerary <span aria-hidden="true">→</span>
                        </button>
                    </div>
                )}
            </main>
        </>
    );
};

export default PlaceSelector;