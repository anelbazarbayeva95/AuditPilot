import { ArrowUpRight, Gauge, Sparkles } from "lucide-react"

import { staggerDelay, useCountUp, useInView, usePrefersReducedMotion } from "@/lib/motion"
import { getScoreBand, provenanceChipClass, scoreBandIndicatorClass, scoreBandLabel } from "@/lib/score"
import { SAMPLE_REPORT_URL } from "./links"

// Every number below is copied from a real audit of python.org on the live
// deployment (10 Dec 2026), the same run as the sample PDF linked under the
// card (docs/sample-report-python-org.pdf). Nothing here is illustrative: a
// landing page that invents metrics would contradict the product it's
// selling. Replace the sample PDF and update this together, or the link
// under the card opens a report with different numbers.
const SAMPLE = {
  site: "python.org",
  date: "10 Dec 2026",
  overall: 72,
  categories: [
    { label: "Accessibility", score: 40 },
    { label: "SEO", score: 95 },
    { label: "Performance", score: 79 },
    { label: "Copy", score: 82 },
    { label: "Visual", score: 72 },
  ],
  // Ranks are the items' real positions in the report's ten-item plan: the
  // model's suggestion sits at 9, below every measured fix.
  actions: [
    { rank: 1, title: "Make ARIA roles match the page structure", detail: "Closes 61 axe-core findings", kind: "measured" as const },
    { rank: 2, title: "Fix the list markup", detail: "Closes 33 findings", kind: "measured" as const },
    { rank: 9, title: "Make call-to-action text specific", detail: "A search button labelled only “GO”", kind: "judgment" as const },
  ],
  // The two tiles under the actions: one measured saving, one refusal to judge.
  saving: { value: "0.5 s", detail: "of load time Lighthouse measured as recoverable (approximate)" },
  undecided: { value: "126", detail: "elements axe-core couldn't decide, listed for manual review and left out of the score" },
}

// How long the bars and numbers take to fill. The band label ("Good") waits
// until they have: "52 /100 · Good" mid-count would contradict the scale.
const FILL_MS = 1100
const ROW_STAGGER_MS = 90

/** A number that counts up with its bar. The real value is what assistive
 *  technology reads; the moving one is hidden from it. */
function CountUp({
  value,
  active,
  delayMs = 0,
  className,
}: {
  value: number
  active: boolean
  delayMs?: number
  className?: string
}) {
  const shown = useCountUp(value, active, FILL_MS, delayMs)
  return (
    <span className={className}>
      <span aria-hidden>{shown}</span>
      <span className="sr-only">{value}</span>
    </span>
  )
}

export function SampleReportPreview() {
  const reducedMotion = usePrefersReducedMotion()
  const [ref, inView] = useInView<HTMLDivElement>()
  const show = inView || reducedMotion

  return (
    <section id="sample" ref={ref} className="scroll-mt-8 px-6 pt-24 sm:px-8" aria-labelledby="sample-heading">
      <div className="mx-auto max-w-[1080px] text-center">
        <div className="text-[11px] font-semibold tracking-[0.15em] text-muted-foreground uppercase">
          A real result
        </div>
        <h2 id="sample-heading" className="mt-2.5 font-display text-3xl font-bold tracking-tight sm:text-[38px]">
          What an audit of {SAMPLE.site} found
        </h2>

        <div
          className="mt-9 grid grid-cols-[minmax(0,1fr)] gap-[18px] rounded-[26px] p-4 text-left shadow-[0_50px_100px_-50px_rgba(20,22,28,0.55)] sm:p-8 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]"
          style={{ background: "linear-gradient(165deg, #1C1F25 0%, #15171C 60%, #121317 100%)" }}
        >
          <div className="rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-5 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
              <div>
                <div className="text-[11px] font-semibold tracking-[0.15em] text-ink-muted uppercase">Overall</div>
                <div className="mt-2 flex items-baseline gap-1.5">
                  <CountUp
                    value={SAMPLE.overall}
                    active={show}
                    className="font-display text-6xl leading-[0.85] font-bold tracking-tight text-ink-foreground tabular-nums"
                  />
                  <span className="text-[15px] text-ink-muted">
                    /100
                    <span data-shown={show} style={staggerDelay(FILL_MS)} className="reveal inline-block">
                      &nbsp;· {scoreBandLabel[getScoreBand(SAMPLE.overall)]}
                    </span>
                  </span>
                </div>
              </div>
              <span className="rounded-full bg-white/[0.08] px-3 py-1.5 text-[11px] font-semibold whitespace-nowrap text-ink-foreground/80">
                {SAMPLE.site} · {SAMPLE.date}
              </span>
            </div>

            <ul className="mt-6 flex flex-col">
              {SAMPLE.categories.map(({ label, score }, index) => {
                const band = getScoreBand(score)
                return (
                  <li
                    key={label}
                    className={`flex items-center gap-4 py-2.5 ${
                      index < SAMPLE.categories.length - 1 ? "border-b border-white/[0.06]" : ""
                    }`}
                  >
                    <span className="w-[96px] shrink-0 text-sm text-ink-foreground">{label}</span>
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/10" aria-hidden>
                      <div
                        className={`h-full rounded-full transition-[width] ease-out ${scoreBandIndicatorClass[band]}`}
                        style={{
                          width: show ? `${score}%` : "0%",
                          transitionDuration: `${FILL_MS}ms`,
                          transitionDelay: `${index * ROW_STAGGER_MS}ms`,
                        }}
                      />
                    </div>
                    <CountUp
                      value={score}
                      active={show}
                      delayMs={index * ROW_STAGGER_MS}
                      className="font-display w-[34px] shrink-0 text-right text-base font-bold text-ink-foreground tabular-nums"
                    />
                  </li>
                )
              })}
            </ul>
          </div>

          <div className="flex flex-col gap-[18px]">
            <div className="rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-5 sm:p-6">
              <div className="text-[11px] font-semibold tracking-[0.15em] text-ink-muted uppercase">From the action plan</div>
              <ul className="mt-4 flex flex-col gap-4">
                {SAMPLE.actions.map((action, index) => (
                  <li
                    key={action.title}
                    data-shown={show}
                    style={staggerDelay(250 + index * 140)}
                    className="reveal flex gap-3.5"
                  >
                    <span className="font-display flex size-6 shrink-0 items-center justify-center rounded-full bg-white/10 text-xs font-bold text-ink-foreground">
                      <span className="sr-only">Rank </span>
                      {action.rank}
                    </span>
                    <div className="min-w-0">
                      <div className="text-[15px] font-semibold text-ink-foreground">{action.title}</div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-[13px] text-ink-muted">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-[2px] text-[11px] font-semibold ${provenanceChipClass[action.kind]}`}
                        >
                          {action.kind === "measured" ? (
                            <Gauge className="size-3" aria-hidden />
                          ) : (
                            <Sparkles className="size-3" aria-hidden />
                          )}
                          {action.kind === "measured" ? "Measured" : "AI judgment"}
                        </span>
                        {action.detail}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
            <div className="grid grid-cols-1 gap-[18px] min-[420px]:grid-cols-2">
              {[SAMPLE.saving, SAMPLE.undecided].map((tile, index) => (
                <div
                  key={tile.value}
                  data-shown={show}
                  style={staggerDelay(700 + index * 140)}
                  className="reveal rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-5"
                >
                  <div className="font-display text-2xl font-bold text-ink-foreground">{tile.value}</div>
                  <div className="mt-1 text-[12px] text-ink-muted">{tile.detail}</div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <a
          href={SAMPLE_REPORT_URL}
          target="_blank"
          rel="noreferrer"
          className="mt-5 inline-flex items-center gap-1.5 text-sm font-semibold text-link underline-offset-4 hover:underline"
        >
          Read the full sample report (PDF)
          <ArrowUpRight className="size-4" aria-hidden />
        </a>
      </div>
    </section>
  )
}
