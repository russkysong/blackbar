import type { SVGProps } from 'react'

/**
 * One stroke icon set for the review app: 16px grid, 1.6 stroke, round joins.
 * Decorative by default (aria-hidden); the button around it carries the label.
 */
type IconProps = SVGProps<SVGSVGElement> & { size?: number }

function Svg({ size = 16, children, ...rest }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className="icon"
      {...rest}
    >
      {children}
    </svg>
  )
}

export const IconCheck = (p: IconProps) => <Svg {...p}><path d="M3 8.5l3.2 3L13 4.5" /></Svg>
export const IconX = (p: IconProps) => <Svg {...p}><path d="M4 4l8 8M12 4l-8 8" /></Svg>
export const IconUndo = (p: IconProps) => (
  <Svg {...p}><path d="M5.5 3.5L3 6l2.5 2.5" /><path d="M3 6h6.5a3.5 3.5 0 010 7H7" /></Svg>
)
export const IconWatch = (p: IconProps) => (
  <Svg {...p}><path d="M4 2.5h8v11l-4-2.8-4 2.8z" /><path d="M8 5.5v3.5M6.25 7.25h3.5" /></Svg>
)
export const IconTrash = (p: IconProps) => (
  <Svg {...p}><path d="M2.5 4h11M6.5 4V2.5h3V4M4 4l.7 9.5h6.6L12 4" /></Svg>
)
export const IconSearch = (p: IconProps) => (
  <Svg {...p}><circle cx="7" cy="7" r="4.25" /><path d="M10.2 10.2L13.5 13.5" /></Svg>
)
export const IconMinus = (p: IconProps) => <Svg {...p}><path d="M3.5 8h9" /></Svg>
export const IconPlus = (p: IconProps) => <Svg {...p}><path d="M8 3.5v9M3.5 8h9" /></Svg>
export const IconLock = (p: IconProps) => (
  <Svg {...p}><rect x="3.5" y="7" width="9" height="6.5" rx="1.25" /><path d="M5.5 7V5a2.5 2.5 0 015 0v2" /></Svg>
)
export const IconChevron = (p: IconProps) => <Svg {...p}><path d="M6 4l4 4-4 4" /></Svg>
export const IconDownload = (p: IconProps) => (
  <Svg {...p}><path d="M8 2.5v8M4.5 7L8 10.5 11.5 7M3 13.5h10" /></Svg>
)
export const IconFile = (p: IconProps) => (
  <Svg {...p}><path d="M4 1.75h5.5L12.5 4.75v9.5H4z" /><path d="M9.5 1.75v3h3" /></Svg>
)
export const IconFindMore = (p: IconProps) => (
  <Svg {...p}><circle cx="7" cy="7" r="4.25" /><path d="M10.2 10.2L13.5 13.5M7 5v4M5 7h4" /></Svg>
)
export const IconAlert = (p: IconProps) => (
  <Svg {...p}><path d="M8 2L14.5 13.5h-13z" /><path d="M8 6.5v3" /><path d="M8 11.6v.1" /></Svg>
)
export const IconDot = (p: IconProps) => <Svg {...p}><circle cx="8" cy="8" r="2.5" fill="currentColor" stroke="none" /></Svg>
