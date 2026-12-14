import React, { useState, useEffect, useRef } from "react";
import './TextBox.css'; // Add styles as needed
import DatePicker from "react-datepicker";
import "react-datepicker/dist/react-datepicker.css";
import FlexCards from "../flexCards/FlexCards";

const TextBox = ({ updateUserData, children }) => {
  const [existing_destinations, setExistingDestinations] = useState([]);
  const [userData, setUserData] = useState({
    source: "",
    destination: "",
    customDestination: "",
    departureDate: null,
    returnDate: null,
    budget: "",
    description: "",
  });

  const [showDropdown, setShowDropdown] = useState(false);
  const [filteredDestinations, setFilteredDestinations] = useState([]);
  const [showCustomField, setShowCustomField] = useState(false);
  const dropdownRef = useRef(null);

  // Fetch destinations when component mounts
  useEffect(() => {
    const fetchDestinations = async () => {
      try {
        const response = await fetch("http://localhost:5000/api/places");
        const destinations = await response.json();
        console.log("Fetched destinations:", destinations);
        setExistingDestinations(destinations);
      } catch (error) {
        console.error("Error fetching places:", error);
        setExistingDestinations([]);
      }
    };
    
    fetchDestinations();
  }, []);

  // Filter destinations based on input
  useEffect(() => {
    if (userData.destination === "") {
      setFilteredDestinations([]);
      return;
    }

    const filtered = existing_destinations.filter(dest => 
      dest.toLowerCase().includes(userData.destination.toLowerCase())
    );
    
    // Add "Other (It may take 3-4 minutes to generate the Graph" option if there are no matches or input doesn't exactly match any destination
    const exactMatch = existing_destinations.some(
      dest => dest.toLowerCase() === userData.destination.toLowerCase()
    );
    
    if (filtered.length === 0 || !exactMatch) {
      setFilteredDestinations([...filtered, "Other (It may take 3-4 minutes to generate the Graph"]);
    } else {
      setFilteredDestinations(filtered);
    }
  }, [userData.destination, existing_destinations]);

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setShowDropdown(false);
      }
    };

    document.addEventListener("mousedown", handleClickOutside);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, []);

  const handleInputChange = (field, value) => {
    let updatedUserData = { ...userData, [field]: value };
    
    // If changing destination field, show dropdown
    if (field === "destination") {
      setShowDropdown(true);
      // If "Other (It may take 3-4 minutes to generate the Graph" was previously selected but now typing, reset custom field
      if (showCustomField && value !== "Other (It may take 3-4 minutes to generate the Graph") {
        setShowCustomField(false);
        updatedUserData = { ...updatedUserData, customDestination: "" };
      }
    }
    
    // For departure date changes, reset return date if it's before the new departure date
    if (field === "departureDate" && updatedUserData.returnDate && value > updatedUserData.returnDate) {
      updatedUserData.returnDate = null;
    }
    
    setUserData(updatedUserData);
    
    // Only send the final destination value to parent
    const dataToUpdate = { ...updatedUserData };
    if (showCustomField && updatedUserData.customDestination) {
      dataToUpdate.destination = updatedUserData.customDestination;
    }
    
    updateUserData(dataToUpdate);
  };

  const handleDestinationSelect = (destination) => {
    if (destination === "Other (It may take 3-4 minutes to generate the Graph") {
      setShowCustomField(true);
      setUserData({ ...userData, destination: "Other (It may take 3-4 minutes to generate the Graph" });
    } else {
      setShowCustomField(false);
      setUserData({ ...userData, destination, customDestination: "" });
      updateUserData({ ...userData, destination });
    }
    setShowDropdown(false);
  };

  // Get today's date for date picker min date
  const today = new Date();
  const OTHER = "Other (It may take 3-4 minutes to generate the Graph";

  return (
    <div className="home-grid">
      <section className="form-panel glass">
        <p className="eyebrow">AI travel planner · knowledge graph</p>
        <h1 className="form-title">
          Discover your next <span className="text-gradient">journey</span>
        </h1>
        <p className="form-description">
          Looking for inspiration and authentic experiences tailored to you?
          You've come to the right place.
        </p>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="source" className="field-label">From</label>
            <input
              type="text"
              id="source"
              className="glass-field"
              placeholder="Where are you starting?"
              value={userData.source}
              onChange={(e) => handleInputChange("source", e.target.value)}
            />
          </div>

          <div className="field destination-container">
            <label htmlFor="destination" className="field-label">To</label>
            <input
              type="text"
              id="destination"
              className="glass-field"
              placeholder="Where do you want to go?"
              autoComplete="off"
              value={userData.destination}
              onChange={(e) => handleInputChange("destination", e.target.value)}
              onFocus={() => setShowDropdown(true)}
            />

            {showDropdown && filteredDestinations.length > 0 && (
              <div ref={dropdownRef} className="destination-dropdown glass glass-strong" role="listbox">
                {filteredDestinations.map((dest, index) => (
                  <div
                    key={index}
                    role="option"
                    aria-selected={dest === userData.destination}
                    className={`dest-option ${dest === OTHER ? "dest-option-other" : ""}`}
                    onClick={() => handleDestinationSelect(dest)}
                  >
                    {dest === OTHER ? "＋ Somewhere new (building its graph takes 3–4 min)" : dest}
                  </div>
                ))}
              </div>
            )}

            {showCustomField && (
              <div className="field custom-destination">
                <label htmlFor="customDestination" className="field-label">New destination</label>
                <input
                  type="text"
                  id="customDestination"
                  className="glass-field"
                  placeholder="Type any city"
                  value={userData.customDestination}
                  onChange={(e) => handleInputChange("customDestination", e.target.value)}
                />
              </div>
            )}
          </div>

          <div className="field">
            <label htmlFor="departureDate" className="field-label">Departure</label>
            <DatePicker
              id="departureDate"
              selected={userData.departureDate}
              onChange={(date) => handleInputChange("departureDate", date)}
              placeholderText="Select date"
              className="glass-field"
              minDate={today}
            />
          </div>

          <div className="field">
            <label htmlFor="returnDate" className="field-label">Return</label>
            <DatePicker
              id="returnDate"
              selected={userData.returnDate}
              onChange={(date) => handleInputChange("returnDate", date)}
              placeholderText="Select date"
              className="glass-field"
              minDate={userData.departureDate || today}
              disabled={!userData.departureDate}
            />
          </div>

          <div className="field field-wide">
            <label htmlFor="budget" className="field-label">Budget</label>
            <input
              type="text"
              id="budget"
              placeholder="e.g. 20000"
              className="glass-field"
              value={userData.budget}
              onChange={(e) => handleInputChange("budget", e.target.value)}
            />
          </div>

          <div className="field field-wide">
            <label htmlFor="description" className="field-label">Your interests</label>
            <textarea
              id="description"
              placeholder="e.g. Mughal history, street food and photography"
              className="glass-field field-textarea"
              value={userData.description}
              onChange={(e) => handleInputChange("description", e.target.value)}
            />
          </div>
        </div>

        {children}
      </section>

      <aside className="hero-panel glass">
        <p className="eyebrow">No destination in mind?</p>
        <h2 className="hero-title">Let us inspire you</h2>
        <FlexCards />
      </aside>
    </div>
  );
};

export default TextBox;