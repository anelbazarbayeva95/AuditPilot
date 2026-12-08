import { ChevronRight, Ruler, Sparkles } from "lucide-react"

import { categoryLabel } from "@/lib/summary"
import { provenanceChipClass, provenanceLabel, provenanceOf, severityChipClass } from "@/lib/score"
import { cn } from "@/lib/utils"
import type { ActionItem, ImpactLevel, EffortLevel, TimingBand } from "@/types/audit"

const IMPACT_LABEL: Record<ImpactLevel, string> = { high: "High", medium: "Medium", low: "Low" }
const EFFORT_LABEL: Record<EffortLevel, string> = { quick: "Quick", moderate: "Moderate", involved: "Involved" }
const TIMING_LABEL: Record<TimingBand, string> = {
  immediate: "Immediate",
  next_sprint: "Next sprint",
  backlog: "Backlog",
}

/**
 * One unit of work in the action list.
 *
 * Deliberately quiet: one card per fix, colour reserved for the critical and
 * high items that genuinely need attention first, and no button pretending to
 * "generate" anything — the fix is the card's own text, written by the
 * backend for this page. How to confirm it worked sits behind a native
 * disclosure, since it's the second thing a reader needs, not the first.
 */
export function ActionCard({ action, ordinal }: { action: ActionItem; ordinal: number }) {
  const elevated = action.severity === "critical" || action.severity === "high"
  const provenance = provenanceOf(action.detection)
  const facts = [
    action.impact ? ["Impact", IMPACT_LABEL[action.impact]] : null,
    action.effort ? ["Effort", EFFORT_LABEL[action.effort]] : null,
    action.timing ? ["When", TIMING_LABEL[action.timing]] : null,
    action.owner ? ["Owner", action.owner] : null,
  ].filter((fact): fact is [string, string] => fact !== null)
  const hasDetail = !!(action.validation || action.primary_standard)

  return (
    <li
      id={`action-${ordinal}`}
      className={cn(
        "relative scroll-mt-24 overflow-hidden rounded-2xl border bg-card p-5 pl-6 break-inside-avoid",
        elevated && "border-l-[3px]",
        action.severity === "critical" && "border-l-severity-critical",
        action.severity === "high" && "border-l-severity-high"
      )}
    >
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-ink text-[11px] font-bold text-ink-foreground">
          {ordinal}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            <h3 className="font-display text-[15px] leading-snug font-bold">{action.title}</h3>
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize",
                elevated ? severityChipClass[action.severity] : "text-muted-foreground"
              )}
            >
              {action.severity}
            </span>
          </div>

          <p className="mt-1.5 text-[13.5px] leading-relaxed text-foreground/80">{action.description}</p>

          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted-foreground">
            <span
              className={cn(
                "inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold",
                provenanceChipClass[provenance]
              )}
            >
              {provenance === "measured" ? (
                <Ruler className="size-3" aria-hidden="true" />
              ) : (
                <Sparkles className="size-3" aria-hidden="true" />
              )}
              {provenanceLabel[provenance]}
            </span>
            <span>
              <span className="font-semibold text-foreground/70">Benefits</span>{" "}
              {action.categories.map(categoryLabel).join(", ")}
            </span>
            {facts.map(([key, value]) => (
              <span key={key}>
                <span className="font-semibold text-foreground/70">{key}</span> {value}
              </span>
            ))}
            {action.findings_resolved > 1 && <span>Closes {action.findings_resolved} findings</span>}
            {action.estimated_saving && (
              <span className="font-semibold text-measured">Saves {action.estimated_saving}</span>
            )}
          </div>

          {hasDetail && (
            <details className="group mt-3">
              <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded text-xs font-semibold text-link focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 [&::-webkit-details-marker]:hidden">
                <ChevronRight className="size-3.5 transition-transform group-open:rotate-90 motion-reduce:transition-none" aria-hidden="true" />
                How to confirm it's fixed
              </summary>
              <div className="mt-2 rounded-xl bg-secondary/60 p-3 text-[13px] leading-relaxed text-foreground/80">
                {action.validation && <p>{action.validation}</p>}
                {action.primary_standard && (
                  <p className={cn("text-xs text-muted-foreground", action.validation && "mt-1.5")}>
                    Standard: {action.primary_standard}
                  </p>
                )}
              </div>
            </details>
          )}
        </div>
      </div>
    </li>
  )
}
