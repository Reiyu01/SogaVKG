import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/noto-sans-tc/wght.css'
import './index.css'
import App from './App.jsx'
import { applyTheme, watchSystemTheme } from './theme'

applyTheme()
watchSystemTheme()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
