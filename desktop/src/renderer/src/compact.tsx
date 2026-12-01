import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { CompactRecording } from './screens/CompactRecording'
import './styles.css'

const container = document.getElementById('root')
if (!container) throw new Error('falta el contenedor #root')

createRoot(container).render(
  <StrictMode>
    <CompactRecording />
  </StrictMode>,
)
