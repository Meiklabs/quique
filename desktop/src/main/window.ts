import { nativeTheme, type BrowserWindowConstructorOptions } from 'electron'

/** Height of the toolbar the window buttons sit in. */
export const TITLE_BAR_HEIGHT = 52

/**
 * Windows and Linux: no title bar and no menu bar; the system's window buttons
 * are drawn over the top-right corner of the app's own bar, in the colours of
 * the surface underneath (styles.css `--chrome` and `--ink`).
 */
export const titleBarOverlay = (dark: boolean) => ({
  ...(dark ? { color: '#242425', symbolColor: '#E7E6EB' } : { color: '#F3F3F3', symbolColor: '#29292C' }),
  height: TITLE_BAR_HEIGHT,
})

export function windowChrome(os: string = process.platform, dark = nativeTheme.shouldUseDarkColors) {
  if (os === 'darwin') {
    return {
      titleBarStyle: 'hiddenInset' as const,
      trafficLightPosition: { x: 18, y: 20 },
      backgroundColor: dark ? '#1B1B1D' : '#FFFFFF',
    }
  }
  const overlay = titleBarOverlay(dark)
  return {
    titleBarStyle: 'hidden' as const,
    titleBarOverlay: overlay,
    autoHideMenuBar: true,
    backgroundColor: overlay.color,
  } satisfies BrowserWindowConstructorOptions
}
