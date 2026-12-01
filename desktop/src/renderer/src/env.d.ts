/// <reference types="vite/client" />

import type { MeikApi } from '../../shared/api'

declare global {
  interface Window {
    meik: MeikApi
  }
}

export {}
