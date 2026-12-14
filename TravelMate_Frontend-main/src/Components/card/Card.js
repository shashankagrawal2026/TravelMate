import React from "react";
import "./Card.css";

// One place on the selection page (frosted glass card).
const Card = ({ title, description, image, rating, onSelect, isSelected, onDetails, reason }) => {
  return (
    <article className={`place-card glass ${isSelected ? "selected" : ""}`}>
      <div className="place-card-media">
        <img src={image} alt={title} loading="lazy" />
        {rating != null && (
          <span className="place-card-rating" aria-label={`Rated ${rating} out of 5`}>
            <span aria-hidden="true">★</span> {rating}
          </span>
        )}
      </div>

      <div className="place-card-body">
        <h3 className="place-card-title">{title}</h3>
        <p className="place-card-address">{description}</p>
        {reason && <p className="why">{reason}</p>}
      </div>

      <div className="place-card-actions">
        <button type="button" onClick={onDetails} className="btn-glass details-button">
          Details
        </button>
        <label className={`select-place ${isSelected ? "on" : ""}`}>
          <input type="checkbox" checked={isSelected} onChange={onSelect} />
          <span>{isSelected ? "✓ In your trip" : "Add to visit"}</span>
        </label>
      </div>
    </article>
  );
};

export default Card;
