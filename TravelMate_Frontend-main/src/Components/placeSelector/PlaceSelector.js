import React, { useState, useEffect, useMemo } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import Card from "../card/Card";
import "../../styles.css";
import "./PlaceSelector.css";
import Modal from "../modal/Modal";
import KnowledgeGraph from "../knowledgeGraph/KnowledgeGraph";

let API_KEY = process.env.REACT_APP_MAPS_API_KEY;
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
        <div className="stylecontainer" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
            <header className="custom-header-places navbar navbar-expand-lg navbar-light">
                <div className="container-fluid">
                    <div className="navbar-brand logo">
                        <img
                            src="/images/logo_main.png"
                            alt="TravelMate"
                            className="logo-img"
                        />
                    </div>
                    <div className="title">
                        <p>Your Personal Travel Guide</p>
                    </div>

                    <div className="d-flex align-items-center">
                        <button className="btn btn-outline-primary me-2">Register</button>
                        <button className="btn btn-primary me-2">Login</button>
                        <div className="form-check form-switch me-3">
                            <input
                                className="form-check-input"
                                type="checkbox"
                                id="darkModeSwitch"
                            />
                        </div>
                    </div>
                </div>
            </header>

            <main className="places-list">
                {isLoading ? (
                    <img src="images/loading-animation.svg" alt="Loading..." style={{height:500, opacity:0.8}}/>
                ) : (
                    <>
                    <div className="kg-controls">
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
                        <div className="suggestions" aria-live="polite">
                            <p className="suggestions-title">Suggested next, based on your picks and interests</p>
                            <ul>
                                {suggestions.map((p) => (
                                    <li key={p.place_id}>
                                        <button type="button" onClick={() => handleSelectPlace(p.place_id)}>Add</button>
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
                            <p>No places found.</p>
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
                            <h2><b>{modalContent.name}</b></h2>
                            <p><b>Address:</b> {modalContent.formatted_address}</p>
                            <div className="rating">
                                <p>Rated {modalContent.rating}/5</p>
                                <img src="https://cdn-icons-png.flaticon.com/512/276/276020.png" style={{height:"20px", width: "20px", marginRight:"10px"}}/>
                                <p> by {modalContent.user_ratings_total} people.</p>
                            </div>
                            <p>Known For: {(modalContent.types || []).join(", ")}</p>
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
                                width="450"
                                height="300"
                                frameBorder="0"
                                referrerPolicy="no-referrer-when-downgrade"
                                src={`https://www.google.com/maps/embed/v1/place?key=${process.env.REACT_APP_MAPS_API_KEY}&q=${encodeURIComponent(modalContent.formatted_address)}`}
                                allowFullScreen>
                            </iframe>
                        </div>
                    )}
                </Modal>

                <div className="event-planner-section">
                    <button
                        className={`event-planner-btn ${selectedPlacesIds.length < 1 ? "disabled" : ""}`}
                        onClick={handleItineraryPlannerClick}
                        disabled={selectedPlacesIds.length < 1}
                    >
                        Itinerary Planner
                    </button>
                </div>
            </main>
        </div>
    );
};

export default PlaceSelector;