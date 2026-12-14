import React, { useState, useEffect } from "react";
import { useLocation } from "react-router-dom";
import Header from "../header/Header";
import EventCards from "../eventCards/EventCards";
import './ItineraryPlanner.css';

const ItineraryPlanner = () => {
  const location = useLocation();
  const { selectedPlacesIds, places, userData } = location.state || {};
  const [fetchedPlan, setFetchedPlan] = useState([]); // State for fetched plan
  const [isLoading, setIsLoading] = useState(true); // Loading state

  // Get the selected place objects
  const selectedPlaces = (places || []).filter((place) =>
    selectedPlacesIds?.includes(place.place_id)
  );

  useEffect(() => {
    if (!selectedPlaces || !userData) {
      setIsLoading(false); // No data to fetch, stop loading
      return;
    }

    // Build the statement from selected places
    let statement = selectedPlaces
      .map((place) => {
        let details = `NAME: '${place.name}' is located in ${place.address}, and has a rating of ${place.rating}. It was chosen by the user`;
        if (place.types && place.types.length > 0) {
          const reasons = place.types.join(", ");
          details += ` because of the following reasons: ${reasons}`;
        }
        return details;
      })
      .join("\n");

    const userInput = `You are an event planner and your task is to plan a series of events for a group of tourists visiting the region of ${userData.destination} between ${userData.departureDate} to ${userData.returnDate}. They have a budget of ${userData.budget}, so plan accordingly.`;

    const fetchEventPlan = async () => {
      try {
        const response = await fetch("http://localhost:5000/api/event-planner", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            selectedPlaces: statement,
            userInput: userInput,
          }),
        });

        if (!response.ok) {
          throw new Error(`HTTP error! Status: ${response.status}`);
        }

        const data = await response.json();
        setFetchedPlan(data || []); // Update state with fetched data
      } catch (error) {
        console.error("Error fetching event plan:", error);
      } finally {
        setIsLoading(false); // Stop loading state
      }
    };

    fetchEventPlan(); // Fetch event plan when component mounts
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // Empty dependency array to run only once when mounted

  return (
    <>
      <Header />
      <main className="page itinerary-page">
        {isLoading ? (
          <div className="loading-panel glass" role="status">
            <div className="loading-orb" aria-hidden="true" />
            <p>Planning your days in {userData ? userData.destination : "your destination"}…</p>
          </div>
        ) : fetchedPlan.length === 0 ? (
          <div className="itinerary-empty glass">
            <h2>No itinerary yet</h2>
            <p>Go back, pick a few places, and we'll plan your days.</p>
          </div>
        ) : (
          <>
            <header className="itinerary-head">
              <p className="eyebrow">Your plan</p>
              <h1 className="page-title">
                {fetchedPlan.length} stops in <span className="text-gradient">{userData.destination}</span>
              </h1>
              <p className="page-subtitle">In visiting order, with timings, transport and tips.</p>
            </header>
            <ol className="itinerary-timeline">
              {fetchedPlan.map((event, index) => (
                <li key={index} className="itinerary-item">
                  <EventCards
                    locations={[event]}
                    indexPrint={index}
                    selectedPlaces={selectedPlaces}
                  />
                </li>
              ))}
            </ol>
          </>
        )}
      </main>
    </>
  );
};

export default ItineraryPlanner;