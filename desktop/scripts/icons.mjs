/**
 * Genera los activos de marca de Quique a partir del logo maestro.
 *
 * Entrada:  quique-logo.svg (raíz del repositorio, 2048x2048, fondo transparente)
 * Salidas:  build/icon.svg, build/icon.png, build/icon.ico, build/icons/*.png,
 *           build/logo.svg, src/renderer/public/{favicon.png,logo.svg}
 *
 * El icono de aplicación es la cabeza del tejón recortada del mismo dibujo y
 * montada sobre un tile redondeado del color de marca. El recorte no inventa
 * nada: sólo cambia el viewBox del arte original, porque la ilustración completa
 * se vuelve ilegible por debajo de 48 px y la cabeza es la parte reconocible.
 *
 * Uso: node scripts/icons.mjs [--check]
 */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { Resvg } from '@resvg/resvg-js'

const here = dirname(fileURLToPath(import.meta.url))
const desktop = resolve(here, '..')
const repo = resolve(desktop, '..')

const MASTER = join(repo, 'quique-logo.svg')
/** Encuadre de la cabeza sobre el lienzo de 2048: snout, corona blanca, antifaz y pecho. */
const HEAD_VIEWBOX = { x: 1000, y: 100, side: 900 }
/**
 * El arte se dibuja más allá del tile (y su viewBox crece en la misma proporción),
 * para que los cortes rectos del encuadre queden fuera de la forma redondeada.
 */
const OVERSCAN = 1.25
const TILE_RADIUS = 214
const PLATE_STOPS = [
  ['#8A3F00', 0],
  ['#6F3000', 0.45],
  ['#4A2000', 1],
]
const SIZES = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
/** Windows usa mapa de bits para los tamaños pequeños y PNG comprimido para los grandes. */
const DIB_MAX = 64

const check = process.argv.includes('--check')
let failures = 0

const master = readFileSync(MASTER, 'utf8')
const artwork = master.slice(master.indexOf('>', master.indexOf('<svg')) + 1, master.lastIndexOf('</svg>')).trim()

const plate = PLATE_STOPS.map(([color, offset]) => `<stop offset="${offset}" stop-color="${color}"/>`).join('')

const box = 1024 * OVERSCAN
const boxOffset = (1024 - box) / 2
const headSide = HEAD_VIEWBOX.side * OVERSCAN
const headX = HEAD_VIEWBOX.x - (headSide - HEAD_VIEWBOX.side) / 2
const headY = HEAD_VIEWBOX.y - (headSide - HEAD_VIEWBOX.side) / 2

const iconSvg = `<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <title>Quique</title>
  <defs>
    <linearGradient id="plate" x1="0" y1="0" x2=".25" y2="1">${plate}</linearGradient>
    <clipPath id="tile"><rect width="1024" height="1024" rx="${TILE_RADIUS}"/></clipPath>
  </defs>
  <g clip-path="url(#tile)">
    <rect width="1024" height="1024" fill="url(#plate)"/>
    <svg x="${boxOffset}" y="${boxOffset}" width="${box}" height="${box}" viewBox="${headX} ${headY} ${headSide} ${headSide}">
${artwork}
    </svg>
  </g>
  <rect x="2" y="2" width="1020" height="1020" rx="${TILE_RADIUS - 1}" fill="none" stroke="#000000" stroke-opacity=".30" stroke-width="6"/>
  <rect x="12" y="12" width="1000" height="1000" rx="${TILE_RADIUS - 9}" fill="none" stroke="#FFFFFF" stroke-opacity=".22" stroke-width="8"/>
</svg>
`

/** El dibujo completo, sin tile, para el hero de la barra lateral y para la documentación. */
const logoSvg = master.replace(/<title>[^<]*<\/title>/, '<title>Quique</title>')

function render(svg, size) {
  return new Resvg(svg, { fitTo: { mode: 'width', value: size } }).render()
}

function dibEntry(image) {
  const { width, height, pixels } = image
  const header = Buffer.alloc(40)
  header.writeUInt32LE(40, 0)
  header.writeInt32LE(width, 4)
  header.writeInt32LE(height * 2, 8)
  header.writeUInt16LE(1, 12)
  header.writeUInt16LE(32, 14)
  header.writeUInt32LE(0, 16)
  header.writeUInt32LE(width * height * 4, 20)

  const pixelsBottomUp = Buffer.alloc(width * height * 4)
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const from = ((height - 1 - y) * width + x) * 4
      const to = (y * width + x) * 4
      // resvg entrega alfa premultiplicado; el DIB de un ICO guarda alfa recto.
      const alpha = pixels[from + 3]
      const straight = (channel) => (alpha === 0 ? 0 : Math.min(255, Math.round((channel * 255) / alpha)))
      pixelsBottomUp[to] = straight(pixels[from + 2])
      pixelsBottomUp[to + 1] = straight(pixels[from + 1])
      pixelsBottomUp[to + 2] = straight(pixels[from])
      pixelsBottomUp[to + 3] = alpha
    }
  }
  // La máscara AND sólo se usa sin canal alfa; con 32 bpp Windows ignora su contenido.
  const mask = Buffer.alloc(Math.ceil(width / 32) * 4 * height)
  return Buffer.concat([header, pixelsBottomUp, mask])
}

function buildIco(entries) {
  const header = Buffer.alloc(6)
  header.writeUInt16LE(0, 0)
  header.writeUInt16LE(1, 2)
  header.writeUInt16LE(entries.length, 4)

  const directory = Buffer.alloc(16 * entries.length)
  let offset = header.length + directory.length
  entries.forEach(({ size, data }, index) => {
    const at = index * 16
    directory[at] = size >= 256 ? 0 : size
    directory[at + 1] = size >= 256 ? 0 : size
    directory.writeUInt16LE(1, at + 4)
    directory.writeUInt16LE(32, at + 6)
    directory.writeUInt32LE(data.length, at + 8)
    directory.writeUInt32LE(offset, at + 12)
    offset += data.length
  })

  return Buffer.concat([header, directory, ...entries.map((entry) => entry.data)])
}

function write(path, data) {
  const label = relative(desktop, path).replace(/\\/g, '/')
  if (check) {
    let current = null
    try {
      current = readFileSync(path)
    } catch {
      current = null
    }
    // Text assets are compared with normalised line endings: git checks them out
    // with CRLF on Windows and LF elsewhere, and that is not a stale asset.
    const same =
      current !== null &&
      (typeof data === 'string'
        ? normaliseEol(current.toString('utf8')) === normaliseEol(data)
        : Buffer.compare(current, data) === 0)
    if (!same) {
      failures += 1
      console.error(`  desactualizado: ${label}`)
    }
    return
  }
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, data)
  console.log(`  ${label}`)
}

function normaliseEol(text) {
  return text.replace(/\r\n/g, '\n')
}

const iconsDir = join(desktop, 'build', 'icons')
const pngBySize = new Map()
for (const size of SIZES) {
  pngBySize.set(size, render(iconSvg, size))
}

const icoEntries = [...pngBySize.keys()]
  .filter((size) => size <= 256)
  .sort((a, b) => a - b)
  .map((size) => {
    const image = pngBySize.get(size)
    return { size, data: size <= DIB_MAX ? dibEntry(image) : image.asPng() }
  })

console.log(check ? 'Comprobando activos de marca de Quique' : 'Generando activos de marca de Quique')
write(join(desktop, 'build', 'icon.svg'), iconSvg)
write(join(desktop, 'build', 'logo.svg'), logoSvg)
write(join(desktop, 'build', 'icon.png'), pngBySize.get(1024).asPng())
write(join(desktop, 'build', 'icon.ico'), buildIco(icoEntries))
for (const size of SIZES) {
  write(join(iconsDir, `${size}x${size}.png`), pngBySize.get(size).asPng())
}
write(join(desktop, 'src', 'renderer', 'public', 'favicon.png'), pngBySize.get(32).asPng())
write(join(desktop, 'src', 'renderer', 'public', 'logo.svg'), logoSvg)

if (check) {
  if (failures > 0) {
    console.error(`\n${failures} activo(s) no coinciden con quique-logo.svg. Ejecuta: pnpm --dir desktop icons`)
    process.exit(1)
  }
  console.log('\nTodos los activos coinciden con quique-logo.svg.')
} else {
  console.log(`\nListo: ${icoEntries.length} tamaños en icon.ico, ${SIZES.length} PNG y 2 copias del logo.`)
}
