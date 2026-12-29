import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'
import { captureTokenFromLocation } from './auth'

// Move a #token=... (or ?token=...) into sessionStorage and clear the address bar
// before anything renders or fetches.
captureTokenFromLocation()

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
