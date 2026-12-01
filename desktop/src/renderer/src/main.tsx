import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { DevPage } from './screens/DevPage'
import './styles.css'

const container = document.getElementById('root')
if (!container) throw new Error('falta el contenedor #root')

// `?dev=1` opens the component page; everything else is the app.
const showComponents = new URLSearchParams(window.location.search).has('dev')

createRoot(container).render(<StrictMode>{showComponents ? <DevPage /> : <App />}</StrictMode>)
