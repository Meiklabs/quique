import type { BrandKey } from './brandMarks'

/**
 * The integrations the app shows, in the order they are offered.
 *
 * `available` means the app can connect it today: its card opens its page. The
 * rest are announced with "Próximamente" and do nothing when clicked.
 */
export interface Integration {
  id: string
  brand: BrandKey
  name: string
  /** Two lines on the card; longer text is cut with an ellipsis. */
  summary: string
  available: boolean
}

export const INTEGRATIONS: readonly Integration[] = [
  {
    id: 'google-calendar',
    brand: 'googleCalendar',
    name: 'Google Calendar',
    summary: 'Titula cada reunión con su evento, muestra las próximas y avisa o graba sola cuando una empieza.',
    available: true,
  },
  {
    id: 'supabase',
    brand: 'supabase',
    name: 'Supabase',
    summary: 'Sube cada reunión terminada al registro del cliente: transcripción, informe y análisis.',
    available: true,
  },
  {
    id: 'asana',
    brand: 'asana',
    name: 'Asana',
    summary: 'Convierte las acciones del informe en tareas, con su responsable y su fecha.',
    available: false,
  },
  {
    id: 'gmail',
    brand: 'gmail',
    name: 'Gmail',
    summary: 'Envía el acta a los asistentes cuando el informe está listo.',
    available: false,
  },
  {
    id: 'outlook',
    brand: 'outlook',
    name: 'Outlook',
    summary: 'El calendario y el correo de Microsoft 365: títulos, avisos y actas por correo.',
    available: false,
  },
  {
    id: 'teams',
    brand: 'teams',
    name: 'Microsoft Teams',
    summary: 'Reconoce la reunión de Teams en curso y publica el resumen en el canal.',
    available: false,
  },
  {
    id: 'slack',
    brand: 'slack',
    name: 'Slack',
    summary: 'Publica el resumen y las acciones en el canal del proyecto.',
    available: false,
  },
  {
    id: 'notion',
    brand: 'notion',
    name: 'Notion',
    summary: 'Guarda cada reunión como una página de la base de datos del equipo.',
    available: false,
  },
  {
    id: 'google-drive',
    brand: 'googleDrive',
    name: 'Google Drive',
    summary: 'Guarda una copia del audio y los documentos en la carpeta del cliente.',
    available: false,
  },
  {
    id: 'zoom',
    brand: 'zoom',
    name: 'Zoom',
    summary: 'Reconoce la reunión de Zoom en curso y trae la grabación de la nube.',
    available: false,
  },
]

export type IntegrationState = 'connected' | 'disconnected' | 'soon'

/** What a card says about itself: connected cards are the only ones in colour. */
export function integrationState(integration: Integration, connected: ReadonlySet<string>): IntegrationState {
  if (!integration.available) return 'soon'
  return connected.has(integration.id) ? 'connected' : 'disconnected'
}
