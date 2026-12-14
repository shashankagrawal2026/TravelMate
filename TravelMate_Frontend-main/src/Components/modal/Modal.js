import React, { useEffect } from "react";
import "./Modal.css";

const Modal = ({ isOpen, onClose, children }) => {
    // Close with the Escape key
    useEffect(() => {
        if (!isOpen) return undefined;
        const onKey = (e) => { if (e.key === "Escape") onClose(); };
        document.addEventListener("keydown", onKey);
        return () => document.removeEventListener("keydown", onKey);
    }, [isOpen, onClose]);

    if (!isOpen) return null;

    return (
        <div className="modal-overlay" onClick={onClose}>
            <div className="modal-content glass glass-strong" role="dialog" aria-modal="true"
                onClick={(e) => e.stopPropagation()}>
                <button type="button" className="close-button" onClick={onClose} aria-label="Close">
                    &times;
                </button>
                {children}
            </div>
        </div>
    );
};

export default Modal;
