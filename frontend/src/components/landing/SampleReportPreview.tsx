import { useEffect, useRef, useState } from "react"
import { ArrowUpRight, Gauge, Sparkles } from "lucide-react"

import { usePrefersReducedMotion } from "@/lib/motion"
import { getScoreBand, provenanceChipClass, scoreBandIndicatorClass, scoreBandLabel } from "@/lib/score"
import { SAMPLE_REPORT_URL } from "./links"

// Every number below is copied from a real audit of python.org on the live
// deployment (8 Dec 2026), the same run as the sample PDF linked under the
// card. Nothing here is illustrative: a landing page that invents metrics
// would contradict the product it's selling.
const SAMPLE = {
  site: "python.org",
  date: "8 Dec 2026",
  overall: 85,
  categories: [
    { label: "Accessibility", score: 100 },
    { label: "SEO", score: 95 },
    { label: "Performance", score: 78 },
    { label: "Copy", score: 65 },
    { label: "Visual", score: 75 },
  ],
  actions: [
    { title: "Stop the layout shifting while it loads", detail: "CLS 0.29, good is ≤ 0.1", kind: "measured" as const },
    { title: "Defer render-blocking stylesheets", detail: "Saves ~334 ms", kind: "measured" as const },
    { title: "Make call-to-action text specific", detail: "A button labelled only “GO”", kind: "judgment" as const },
  ],
}

/** Fires once the wrapped element scrolls into view, then stops observing. */
function useInView<T extends HTMLElement>(threshold = 0.25) {
  const ref = useRef<T | null>(null)
  const [inView, setInView] = useState(false)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          setInView(true)
          observer.disconnect()
        }
      },
      { threshold }
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [threshold])

  return [ref, inView] as const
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
          className="mt-9 grid gap-[18px] rounded-[26px] p-6 text-left shadow-[0_50px_100px_-50px_rgba(20,22,28,0.55)] sm:p-8 lg:grid-cols-[0.9fr_1.1fr]"
          style={{ background: "linear-gradient(165deg, #1C1F25 0%, #15171C 60%, #121317 100%)" }}
        >
          <div className="rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-6">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="text-[11px] font-semibold tracking-[0.15em] text-ink-muted uppercase">Overall</div>
                <div className="mt-2 flex items-baseline gap-1.5">
                  <span className="font-display text-6xl leading-[0.85] font-bold tracking-tight text-ink-foreground">
                    {SAMPLE.overall}
                  </span>
                  <span className="text-[15px] text-ink-muted">/100 · {scoreBandLabel[getScoreBand(SAMPLE.overall)]}</span>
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
                        className={`h-full rounded-full transition-[width] duration-[1100ms] ease-out ${scoreBandIndicatorClass[band]}`}
                        style={{ width: show ? `${score}%` : "0%" }}
                      />
                    </div>
                    <span className="font-display w-[34px] shrink-0 text-right text-base font-bold text-ink-foreground">
                      {score}
                    </span>
                  </li>
                )
              })}
            </ul>
          </div>

          <div className="flex flex-col gap-[18px]">
            <div className="rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-6">
              <div className="text-[11px] font-semibold tracking-[0.15em] text-ink-muted uppercase">Top actions</div>
              <ol className="mt-4 flex flex-col gap-4">
                {SAMPLE.actions.map((action, index) => (
                  <li key={action.title} className="flex gap-3.5">
                    <span className="font-display flex size-6 shrink-0 items-center justify-center rounded-full bg-white/10 text-xs font-bold text-ink-foreground">
                      {index + 1}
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
              </ol>
            </div>
            <div className="grid grid-cols-2 gap-[18px]">
              <div className="rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-5">
                <div className="font-display text-2xl font-bold text-ink-foreground">0.6 s</div>
                <div className="mt-1 text-[12px] text-ink-muted">of load time Lighthouse measured as recoverable (approximate)</div>
              </div>
              <div className="rounded-[18px] border border-white/[0.07] bg-white/[0.035] p-5">
                <div className="font-display text-2xl font-bold text-ink-foreground">4 hidden</div>
                <div className="mt-1 text-[12px] text-ink-muted">slideshow headings skipped, and the report says so</div>
              </div>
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
