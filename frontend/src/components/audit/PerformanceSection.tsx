import { Gauge } from "lucide-react"

import { CategoryScoreHeader } from "@/components/audit/CategoryScoreHeader"
import { RecommendationList } from "@/components/audit/RecommendationList"
import { UnavailablePanel } from "@/components/audit/UnavailablePanel"
import { Card, CardContent } from "@/components/ui/card"
import { describeUnavailable } from "@/lib/issueText"
import {
  formatMetric,
  formatThreshold,
  METRIC_RATING_LABEL,
  METRICS,
  rateMetric,
  type MetricDefinition,
  type MetricRating,
} from "@/lib/metrics"
import { cn } from "@/lib/utils"
import type { CategoryResult, PerformanceOpportunity } from "@/types/audit"

const RATING_TEXT: Record<MetricRating, string> = {
  good: "text-status-good",
  "needs-work": "text-status-needs-work",
  poor: "text-status-poor",
}

/**
 * Performance as measured: each Lighthouse metric against its published
 * threshold, the opportunities Lighthouse quantified on this page, then any
 * threshold findings.
 *
 * This used to be a generic category card, which meant a page with no metric
 * over its threshold said "No issues found — performance is in great shape"
 * directly above an action list ranking a measured performance fix third.
 * Opportunities are real measurements whether or not a metric crossed a line,
 * so the clean-state message now says exactly which of the two is true.
 */
export function PerformanceSection({ result, pageUrl }: { result: CategoryResult; pageUrl?: string | null }) {
  const raw = (result.raw_data ?? {}) as {
    metrics?: Record<string, number | null | undefined>
    opportunities?: PerformanceOpportunity[]
  }
  const metrics = METRICS.flatMap((definition) => {
    const value = raw.metrics?.[definition.key]
    return typeof value === "number" ? [{ definition, value }] : []
  })
  const opportunities = Array.isArray(raw.opportunities) ? raw.opportunities : []

  return (
    <Card id="performance" className="scroll-mt-6 rounded-[22px] p-8 shadow-none">
      <div className="flex items-center gap-2.5 font-display text-xl font-bold">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-[9px] bg-secondary">
          <Gauge className="size-4" />
        </span>
        Performance
      </div>
      <CardContent className="p-0">
        {result.score === null ? (
          <div className="mt-5">
            <UnavailablePanel {...describeUnavailable("performance", result.summary)} />
          </div>
        ) : (
          <>
            <div className="mt-5">
              <CategoryScoreHeader score={result.score} />
            </div>
            {result.summary && <p className="mt-3 text-[13px] text-muted-foreground">{result.summary}</p>}

            {metrics.length > 0 && (
              <section id="performance-metrics" className="mt-7 scroll-mt-24">
                <h3 className="text-[11px] font-semibold tracking-[0.1em] text-muted-foreground uppercase">
                  Measured metrics
                </h3>
                <ul className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {metrics.map(({ definition, value }) => (
                    <MetricTile key={definition.key} definition={definition} value={value} />
                  ))}
                </ul>
              </section>
            )}

            {opportunities.length > 0 && (
              <section id="performance-opportunities" className="mt-7 scroll-mt-24">
                <h3 className="text-[11px] font-semibold tracking-[0.1em] text-muted-foreground uppercase">
                  Opportunities measured on this page
                </h3>
                <ul className="mt-2 divide-y">
                  {opportunities.slice(0, 5).map((opportunity) => (
                    <li key={opportunity.audit_id} className="py-3">
                      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                        <span className="text-sm font-semibold">{opportunity.title}</span>
                        {savingsOf(opportunity) && (
                          <span className="rounded-full bg-measured-bg px-2 py-0.5 text-xs font-semibold text-measured">
                            Saves {savingsOf(opportunity)}
                          </span>
                        )}
                      </div>
                      {opportunity.resources.map((resource) => (
                        <div key={resource} className="mt-1 font-mono text-xs break-all text-muted-foreground">
                          {resource}
                        </div>
                      ))}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {result.recommendations.length === 0 && opportunities.length > 0 ? (
              <p className="mt-5 rounded-xl border border-dashed p-4 text-[13px] leading-relaxed text-muted-foreground">
                No metric crossed its threshold. The opportunities above are measured
                improvements, and the action list draws on them.
              </p>
            ) : (
              <RecommendationList
                items={result.recommendations}
                pageUrl={pageUrl}
                emptyStateDetail="Every measured metric is within its threshold and Lighthouse found no savings to make."
                idPrefix="performance"
              />
            )}
          </>
        )}
      </CardContent>
    </Card>
  )
}

function MetricTile({ definition, value }: { definition: MetricDefinition; value: number }) {
  const rating = rateMetric(definition, value)
  // A 0 .. 1.5 x "poor" track, so the poor band is visible even when good.
  const scale = definition.poor * 1.5
  const position = Math.min(value / scale, 1) * 100
  const goodPct = (definition.good / scale) * 100
  const poorPct = (definition.poor / scale) * 100

  return (
    <li className="rounded-xl border p-3.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-xs font-bold tracking-wide" title={definition.label}>
          {definition.short}
        </span>
        <span className="truncate text-[11px] text-muted-foreground">{definition.label}</span>
      </div>
      <div className="mt-1 font-display text-2xl font-bold tabular-nums">
        {formatMetric(definition, value)}
        {definition.unit && <span className="ml-1 font-sans text-xs font-medium text-muted-foreground">ms</span>}
      </div>
      <div className="relative mt-2.5 flex h-1.5 rounded-full" aria-hidden="true">
        <span className="h-full rounded-l-full bg-[var(--status-good-bar)]" style={{ width: `${goodPct}%` }} />
        <span className="h-full bg-[var(--status-needs-work-bar)]" style={{ width: `${poorPct - goodPct}%` }} />
        <span className="h-full flex-1 rounded-r-full bg-[var(--status-poor-bar)]" />
        <span
          className="absolute -top-1 h-3.5 w-[3px] -translate-x-1/2 rounded-sm bg-foreground ring-2 ring-card"
          style={{ left: `${position}%` }}
        />
      </div>
      <div className="mt-2 text-[11px] text-muted-foreground">
        <span className={cn("mr-1.5 font-bold", RATING_TEXT[rating])}>{METRIC_RATING_LABEL[rating]}</span>
        {formatThreshold(definition)}
      </div>
    </li>
  )
}

function savingsOf(opportunity: PerformanceOpportunity): string | null {
  const parts = [
    opportunity.savings_ms ? `${Math.round(opportunity.savings_ms).toLocaleString("en-US")} ms` : null,
    opportunity.savings_bytes ? `${Math.round(opportunity.savings_bytes / 1024).toLocaleString("en-US")} KB` : null,
  ].filter(Boolean)
  return parts.length ? parts.join(" · ") : null
}
