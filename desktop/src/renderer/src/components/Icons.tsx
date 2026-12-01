import type { SVGProps } from 'react'

/**
 * The icon set. Every glyph is 16 px on a 16-unit grid, inherits `currentColor`
 * and takes no fill of its own, so it follows the surrounding text.
 */
type IconProps = SVGProps<SVGSVGElement> & { size?: number }

function Svg({ size = 16, children, ...props }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...props}
    >
      {children}
    </svg>
  )
}

export const IconSearch = (props: IconProps) => (
  <Svg {...props}>
    <circle cx="7" cy="7" r="4.25" />
    <path d="m10.2 10.2 3 3" />
  </Svg>
)

export const IconMicrophone = (props: IconProps) => (
  <Svg {...props}>
    <rect x="6" y="2" width="4" height="7" rx="2" />
    <path d="M3.5 7.5a4.5 4.5 0 0 0 9 0M8 12v2" />
  </Svg>
)

export const IconMeetings = (props: IconProps) => (
  <Svg {...props}>
    <rect x="2.5" y="3" width="11" height="10" rx="2" />
    <path d="M2.5 6.5h11M5.5 3v3M10.5 3v3" />
  </Svg>
)

export const IconWave = (props: IconProps) => (
  <Svg {...props}>
    <path d="M2 8h1.5M5 4.5v7M8 2.5v11M11 5.5v5M14 7h0.5" />
  </Svg>
)

export const IconBook = (props: IconProps) => (
  <Svg {...props}>
    <path d="M3 3.5A1.5 1.5 0 0 1 4.5 2H13v12H4.5A1.5 1.5 0 0 1 3 12.5v-9Z" />
    <path d="M3 11.5h10" />
  </Svg>
)

export const IconSettings = (props: IconProps) => (
  <Svg {...props}>
    <circle cx="8" cy="8" r="2.25" />
    <path d="M8 1.75v1.6M8 12.65v1.6M2.6 4.9l1.4.8M12 10.3l1.4.8M2.6 11.1l1.4-.8M12 5.7l1.4-.8" />
  </Svg>
)

/** A sparkle wand: "propose this for me" rather than "edit it myself". */
export const IconWand = (props: IconProps) => (
  <Svg {...props}>
    <path d="M10.5 3.5 13 6l-6.5 6.5L4 10l6.5-6.5Z" />
    <path d="M9 2v2M3 5.5h2M12 12.5v2M10.5 14h2" />
  </Svg>
)

export const IconSidebar = (props: IconProps) => (
  <Svg {...props}>
    <rect x="2" y="3" width="12" height="10" rx="2" />
    <path d="M6.5 3v10" />
  </Svg>
)

export const IconChevronLeft = (props: IconProps) => (
  <Svg {...props}>
    <path d="m9.5 3.5-4 4.5 4 4.5" />
  </Svg>
)

export const IconChevronRight = (props: IconProps) => (
  <Svg {...props}>
    <path d="m6.5 3.5 4 4.5-4 4.5" />
  </Svg>
)

export const IconChevronDown = (props: IconProps) => (
  <Svg {...props}>
    <path d="m3.5 6 4.5 4 4.5-4" />
  </Svg>
)

export const IconClose = (props: IconProps) => (
  <Svg {...props}>
    <path d="m4 4 8 8M12 4l-8 8" />
  </Svg>
)

export const IconAlert = (props: IconProps) => (
  <Svg {...props}>
    <path d="M8 2.5 14 13H2L8 2.5Z" />
    <path d="M8 6.5v3M8 11.2h.01" />
  </Svg>
)

export const IconCheck = (props: IconProps) => (
  <Svg {...props}>
    <path d="m3 8.5 3.2 3L13 4.5" />
  </Svg>
)

export const IconPlus = (props: IconProps) => (
  <Svg {...props}>
    <path d="M8 3.5v9M3.5 8h9" />
  </Svg>
)

export const IconFolder = (props: IconProps) => (
  <Svg {...props}>
    <path d="M2 4.5A1.5 1.5 0 0 1 3.5 3h2.4l1.3 1.6h5.3A1.5 1.5 0 0 1 14 6.1v5.4A1.5 1.5 0 0 1 12.5 13h-9A1.5 1.5 0 0 1 2 11.5v-7Z" />
  </Svg>
)

export const IconTag = (props: IconProps) => (
  <Svg {...props}>
    <path d="M7.6 2.5H2.5v5.1l5.9 5.9a1.1 1.1 0 0 0 1.6 0l3.5-3.5a1.1 1.1 0 0 0 0-1.6L7.6 2.5Z" />
    <path d="M5.3 5.3h.01" />
  </Svg>
)

export const IconTrash = (props: IconProps) => (
  <Svg {...props}>
    <path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.1A1.2 1.2 0 0 0 6.3 13.8h3.4a1.2 1.2 0 0 0 1.2-1.2l.6-8.1M6.8 7v4M9.2 7v4" />
  </Svg>
)

export const IconUsers = (props: IconProps) => (
  <Svg {...props}>
    <circle cx="6" cy="5.5" r="2.25" />
    <path d="M2 13c.4-2.2 2-3.5 4-3.5s3.6 1.3 4 3.5" />
    <path d="M10.5 3.4a2.25 2.25 0 0 1 0 4.2M11.8 9.7c1.2.4 2 1.6 2.2 3.3" />
  </Svg>
)

export const IconPlay = (props: IconProps) => (
  <Svg {...props}>
    <path d="M5 3.5 12.5 8 5 12.5v-9Z" fill="currentColor" stroke="none" />
  </Svg>
)

export const IconPause = (props: IconProps) => (
  <Svg {...props}>
    <path d="M5.5 3.5v9M10.5 3.5v9" strokeWidth={2} />
  </Svg>
)

export const IconPencil = (props: IconProps) => (
  <Svg {...props}>
    <path d="M10.4 2.9a1.6 1.6 0 0 1 2.3 0l.4.4a1.6 1.6 0 0 1 0 2.3l-7.1 7.1-3 .7.7-3 7.1-7.1Z" />
  </Svg>
)

export const IconCopy = (props: IconProps) => (
  <Svg {...props}>
    <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
    <path d="M10.5 5.5V4A1.5 1.5 0 0 0 9 2.5H4A1.5 1.5 0 0 0 2.5 4v5A1.5 1.5 0 0 0 4 10.5h1.5" />
  </Svg>
)

export const IconRefresh = (props: IconProps) => (
  <Svg {...props}>
    <path d="M13 8a5 5 0 1 1-1.6-3.7" />
    <path d="M13 2.5V5h-2.5" />
  </Svg>
)

/** Four tiles, one set apart: services that plug into the app. */
export const IconIntegrations = (props: IconProps) => (
  <Svg {...props}>
    <rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1.2" />
    <rect x="2.5" y="9" width="4.5" height="4.5" rx="1.2" />
    <rect x="9" y="9" width="4.5" height="4.5" rx="1.2" />
    <path d="M11.25 2.5v4.5M9 4.75h4.5" />
  </Svg>
)
