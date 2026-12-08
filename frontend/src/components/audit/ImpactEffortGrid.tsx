import type { ActionItem } from "@/types/audit"

interface Cell {
  title: string
  hint: string
  impact: "high" | "lower"
  effort: "quick" | "more"
}

const CELLS: Cell[] = [
  { title: "Quick wins", hint: "High impact, quick to do", impact: "high", effort: "quick" },
  { title: "Projects", hint: "High impact, more effort", impact: "high", effort: "more" },
  { title: "Fill-ins", hint: "Lower impact, quick to do", impact: "lower", effort: "quick" },
  { title: "Later", hint: "Lower impact, more effort", impact: "lower", effort: "more" },
]

/**
 * The action list as a 2x2 of impact against effort, using the backend's own
 * ratings (agents/prioritization.py) — the same values printed on each card.
 * Each number jumps to its card. Actions without both ratings aren't placed
 * on the grid rather than being guessed into a quadrant.
 */
export function ImpactEffortGrid({ actions }: { actions: ActionItem[] }) {
  const placed = actions.map((action, index) => ({
    ordinal: index + 1,
    title: action.title,
    impact: action.impact ? (action.impact === "high" ? "high" : "lower") : null,
    effort: action.effort ? (action.effort === "quick" ? "quick" : "more") : null,
  }))
  const unrated = placed.filter((item) => !item.impact || !item.effort).length

  return (
    <div className="mt-6">
      <div className="grid grid-cols-2 gap-2" role="list" aria-label="Actions by impact and effort">
        {CELLS.map((cell) => {
          const items = placed.filter((item) => item.impact === cell.impact && item.effort === cell.effort)
          return (
            <div key={cell.title} role="listitem" className="rounded-xl border bg-background p-3">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-[13px] font-semibold">{cell.title}</span>
                <span className="text-[11px] text-muted-foreground">{cell.hint}</span>
              </div>
              <div className="mt-2 flex min-h-7 flex-wrap gap-1.5">
                {items.length === 0 ? (
                  <span className="text-xs text-muted-foreground">None</span>
                ) : (
                  items.map((item) => (
                    <a
                      key={item.ordinal}
                      href={`#action-${item.ordinal}`}
                      title={item.title}
                      aria-label={`Action ${item.ordinal}: ${item.title}`}
                      className="flex size-7 items-center justify-center rounded-full bg-ink text-[11px] font-bold text-ink-foreground transition hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                    >
                      {item.ordinal}
                    </a>
                  ))
                )}
              </div>
            </div>
          )
        })}
      </div>
      {unrated > 0 && (
        <p className="mt-2 text-xs text-muted-foreground">
          {unrated === 1 ? "1 action has" : `${unrated} actions have`} no impact or effort rating
          and isn't placed on the grid.
        </p>
      )}
    </div>
  )
}
