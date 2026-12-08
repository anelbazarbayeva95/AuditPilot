import type { ElementBox } from "@/types/audit"

/** The viewport capture and the measured boxes of flagged elements on it. */
export interface PageCapture {
  src: string
  boxes: Map<string, ElementBox>
}

/** Null when there's nothing honest to draw on: no capture, or a failed one. */
export function pageCaptureOf(report: {
  screenshot_viewport_base64: string | null
  screenshot_quality?: { status: string } | null
  element_boxes?: ElementBox[]
}): PageCapture | null {
  if (!report.screenshot_viewport_base64 || report.screenshot_quality?.status === "degraded") return null
  return {
    src: `data:image/png;base64,${report.screenshot_viewport_base64}`,
    boxes: new Map((report.element_boxes ?? []).map((box) => [box.selector, box])),
  }
}
