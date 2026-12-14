import React, { useState } from "react";
import "./FlexCards.css";

// Expanding image cards: the selected one grows and shows its caption.
const FlexCards = () => {
  const [selectedCard, setSelectedCard] = useState(1);
  const cards = 
    [
      {
          "id": 1,
          "icon": "1",
          "title": "Great Wall of China",
          "description": "An ancient series of walls and fortifications, the Great Wall stretches across northern China.",
          "backgroundImage": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRc3QJGKLAIqUpr3AIM2L9wiPOf-StXRKBgqw&s"
      },
      {
          "id": 2,
          "icon": "2",
          "title": "Christ the Redeemer",
          "description": "A colossal statue of Jesus Christ in Rio de Janeiro, Brazil, symbolizing peace and welcoming.",
          "backgroundImage": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTowzxEbT9PVCIPEasewys8l-cDCKyMTPOk5Q&s"
      },
      {
          "id": 3,
          "icon": "3",
          "title": "Machu Picchu",
          "description": "An ancient Incan city set high in the Andes Mountains in Peru, known for its archaeological significance.",
          "backgroundImage": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQwFexZrjZPGcMJBZlz-B0paa3MpRojdZRglA&s"
      },
      {
          "id": 4,
          "icon": "4",
          "title": "Colosseum",
          "description": "An iconic symbol of Imperial Rome, this ancient amphitheater is renowned for its architectural grandeur.",
          "backgroundImage": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcR7RdM_gGUlQZaE9Ivq1vta0lGUT6PRn0C4uQ&s"
      }
  ]
  

  return (
    <div className="flex-cards" role="group" aria-label="Destination ideas">
      {cards.map((card) => {
        const active = selectedCard === card.id;
        return (
          <button
            type="button"
            key={card.id}
            className={`flex-card ${active ? "active" : ""}`}
            style={{ backgroundImage: `url(${card.backgroundImage})` }}
            onClick={() => setSelectedCard(card.id)}
            aria-label={card.title}
            aria-pressed={active}
          >
            <span className="flex-card-caption">
              <span className="flex-card-title">{card.title}</span>
              <span className="flex-card-text">{card.description}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
};

export default FlexCards;
