import { useState } from "react"

import type { PageCapture } from "@/lib/capture"
import type { ElementBox } from "@/types/audit"

/** Zoom applied to the capture, so a 36 px icon button isn't a speck. */
const ZOOM = 2
/** Height of the window onto the capture, as a fraction of its width. */
const WINDOW_RATIO = 0.56
/** Until the image reports its own size: the audit's 1280x900 viewport. */
const DEFAULT_ASPECT = 1280 / 900

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max)

/**
 * Outlines one flagged element on the real above-the-fold capture.
 *
 * The box is a browser measurement for this exact selector (see
 * backend/screenshot.py) — nothing here estimates a position. The view is a
 * window onto the capture at 2x, centred on the element and clamped to the
 * capture's edges, with the rest of the page dimmed.
 */
export function ElementLocator({ capture, box }: { capture: PageCapture; box: ElementBox }) {
  const [aspect, setAspect] = useState(DEFAULT_ASPECT)

  // Everything in window units: 1 = the window's width (x) or height (y).
  const imageHeight = (ZOOM / aspect) / WINDOW_RATIO
  const centreX = (box.left + box.width / 2) * ZOOM
  const centreY = (box.top + box.height / 2) * imageHeight
  const offsetX = clamp(centreX - 0.5, 0, ZOOM - 1)
  const offsetY = clamp(centreY - 0.5, 0, Math.max(imageHeight - 1, 0))
  const pct = (value: number) => `${(value * 100).toFixed(3)}%`

  return (
    <figure className="m-0">
      <div
        className="relative w-full overflow-hidden rounded-lg border bg-secondary"
        style={{ aspectRatio: `${1 / WINDOW_RATIO}` }}
      >
        <img
          src={capture.src}
          alt=""
          className="absolute max-w-none"
          style={{ width: pct(ZOOM), left: pct(-offsetX), top: pct(-offsetY) }}
          onLoad={(event) => {
            const { naturalWidth, naturalHeight } = event.currentTarget
            if (naturalWidth && naturalHeight) setAspect(naturalWidth / naturalHeight)
          }}
        />
        <span
          aria-hidden="true"
          className="absolute rounded-[4px] border-2 border-severity-critical"
          style={{
            left: pct(centreX - offsetX),
            top: pct(centreY - offsetY),
            width: `max(${pct(box.width * ZOOM)}, 16px)`,
            height: `max(${pct(box.height * imageHeight)}, 16px)`,
            transform: "translate(-50%, -50%)",
            boxShadow: "0 0 0 3px rgb(255 255 255 / 0.85), 0 0 0 999px rgb(22 24 29 / 0.32)",
          }}
        />
      </div>
      <figcaption className="mt-1.5 text-xs text-muted-foreground">
        Outlined on the above-the-fold capture taken during the audit.
      </figcaption>
    </figure>
  )
}
