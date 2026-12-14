import React, { useState } from "react";
import { useNavigate } from 'react-router-dom';
import "./HomePage.css";
import Header from "../header/Header";
import TextBox from "../textBox/TextBox";

const HomePage = () => {
    const navigate = useNavigate();

    const [userData, setUserData] = useState({
        source: "",
        destination: "",
        departureDate: null,
        returnDate: null,
        budget: "",
        description: "",
    });
    // Callback to update userData from TextBox
    const updateUserData = (newUserData) => {
        setUserData(newUserData);
    };

    // Function to navigate with state
    const goToPlaceSelector = () => {
        navigate('/place-selector', {
            state: {
                userData: userData,
            },
        });
    };
    return (
        <>
            <Header />
            <main className="page home">
                <TextBox updateUserData={updateUserData}>
                    <button type="button" onClick={goToPlaceSelector} className="btn-accent btn-lg recommend-btn">
                        Recommend places <span aria-hidden="true">→</span>
                    </button>
                </TextBox>
            </main>
        </>
    );
};

export default HomePage;
