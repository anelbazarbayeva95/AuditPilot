/**
 * Field-standard thresholds for each Lighthouse metric the backend records.
 * Core Web Vitals use Google's published values; FCP, TBT and Speed Index use
 * Lighthouse's. Mirrors `_METRICS` in backend/pdf_report.py, so the dashboard
 * and the PDF rate the same number the same way.
 */
export interface MetricDefinition {
  key: string
  label: string
  short: string
  unit: "ms" | ""
  /** At or below: good. */
  good: number
  /** Above: poor. Between the two: needs improvement. */
  poor: number
  /** Core Web Vitals are the three Google uses as ranking signals. */
  coreWebVital: boolean
}

export const METRICS: MetricDefinition[] = [
  { key: "lcp_ms", label: "Largest Contentful Paint", short: "LCP", unit: "ms", good: 2500, poor: 4000, coreWebVital: true },
  { key: "cls", label: "Cumulative Layout Shift", short: "CLS", unit: "", good: 0.1, poor: 0.25, coreWebVital: true },
  { key: "inp_ms", label: "Interaction to Next Paint", short: "INP", unit: "ms", good: 200, poor: 500, coreWebVital: true },
  { key: "fcp_ms", label: "First Contentful Paint", short: "FCP", unit: "ms", good: 1800, poor: 3000, coreWebVital: false },
  { key: "tbt_ms", label: "Total Blocking Time", short: "TBT", unit: "ms", good: 200, poor: 600, coreWebVital: false },
  { key: "speed_index_ms", label: "Speed Index", short: "SI", unit: "ms", good: 3400, poor: 5800, coreWebVital: false },
]

export type MetricRating = "good" | "needs-work" | "poor"

export const METRIC_RATING_LABEL: Record<MetricRating, string> = {
  good: "Good",
  "needs-work": "Needs improvement",
  poor: "Poor",
}

export function rateMetric(definition: MetricDefinition, value: number): MetricRating {
  if (value <= definition.good) return "good"
  if (value <= definition.poor) return "needs-work"
  return "poor"
}

export function formatMetric(definition: MetricDefinition, value: number): string {
  return definition.unit === "" ? value.toFixed(2) : Math.round(value).toLocaleString("en-US")
}

export function formatThreshold(definition: MetricDefinition): string {
  return definition.unit === ""
    ? `Good ≤ ${definition.good}`
    : `Good ≤ ${definition.good.toLocaleString("en-US")} ms`
}
