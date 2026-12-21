import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/stix-two-text/400.css'
import '@fontsource/stix-two-text/600.css'
import '@fontsource-variable/public-sans'
import './styles.css'
import { App } from './App'
import { startLive } from './api'

startLive()
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
