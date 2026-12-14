import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import './styles.css';
import './custom.scss';
import './theme.css';   // glass theme: loaded last so it wins over Bootstrap

import App from './App';
const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(
<React.StrictMode>
    <BrowserRouter>
        <App /> 
    </BrowserRouter>
</React.StrictMode>
);
