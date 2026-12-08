import { Info } from "lucide-react"

import { ActionCard } from "@/components/audit/ActionCard"
import { ImpactEffortGrid } from "@/components/audit/ImpactEffortGrid"
import { Card, CardContent } from "@/components/ui/card"
import { actionsOf } from "@/lib/summary"
import type { StructuredAuditReport } from "@/types/audit"

/**
 * The cross-category priority list — a work list, not a findings dump.
 *
 * Consolidation happens in the backend (`actions.py`) so the PDF and the UI
 * can't disagree about what the plan is: findings that share one fix become
 * one action naming every category it benefits, and outcome metrics like the
 * Lighthouse score are held out as success measures rather than listed as
 * tasks. "Improve the Lighthouse score" tells nobody what to change; the
 * render-blocking file it names does.
 */
export function PrioritizedRecommendations({ report }: { report: StructuredAuditReport }) {
  const actions = actionsOf(report)
  const kpiNotes = report.kpi_notes ?? []

  return (
    <Card className="rounded-[22px] p-10 shadow-none">
      <h2 className="font-display text-[28px] font-bold tracking-tight">Action list</h2>
      <p className="mt-2 max-w-[68ch] text-sm leading-relaxed text-muted-foreground">
        Each entry is one unit of work, ranked by when it should be scheduled. Where a single fix
        resolves findings in more than one category, it appears once and names them all.
      </p>

      <CardContent className="mt-6 p-0">
        {actions.length === 0 ? (
          <p className="text-sm text-muted-foreground">No action items — everything looks good.</p>
        ) : (
          <>
            <ImpactEffortGrid actions={actions} />
            <ol className="mt-6 flex flex-col gap-3">
              {actions.map((action, index) => (
                <ActionCard key={action.key} action={action} ordinal={index + 1} />
              ))}
            </ol>
          </>
        )}

        {kpiNotes.length > 0 && (
          <div className="mt-6 flex items-start gap-3 rounded-2xl bg-measured-bg p-4">
            <Info className="mt-0.5 size-4 shrink-0 text-measured" aria-hidden="true" />
            <div className="text-[13px] leading-relaxed text-foreground/80">
              <span className="font-semibold">How you'll know it worked.</span>
              <ul className="mt-1 flex flex-col gap-1">
                {kpiNotes.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
