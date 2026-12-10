import { ClipboardList, FileSearch, Globe, Sparkles } from "lucide-react"

import { staggerDelay, useInView, usePrefersReducedMotion } from "@/lib/motion"

const STEPS = [
  {
    icon: Globe,
    tool: "Playwright + Chromium",
    title: "Render the page",
    description: "Loads the live page in a real browser and reads the DOM: headings, images, buttons, form fields, metadata.",
  },
  {
    icon: FileSearch,
    tool: "axe-core + Lighthouse",
    title: "Measure",
    description: "axe-core's WCAG 2.2 A and AA rules for accessibility, on-page SEO checks, and a Lighthouse lab run for Core Web Vitals.",
  },
  {
    icon: Sparkles,
    tool: "Gemini",
    title: "Judge, labelled as judgment",
    description: "Reviews copy and visual design from the text and screenshots, with a stated confidence per point.",
  },
  {
    icon: ClipboardList,
    tool: "AuditPilot",
    title: "Plan",
    description: "Merges findings into ranked fixes, with the evidence, the standard, and how to verify each one.",
  },
]

// Each step's card and rail segment arrive in turn, at this interval, so the
// four steps read as a pipeline rather than four tiles.
const STEP_MS = 320

export function HowItWorks() {
  const reducedMotion = usePrefersReducedMotion()
  const [ref, inView] = useInView<HTMLDivElement>()
  const show = inView || reducedMotion

  return (
    <section id="how-it-works" className="scroll-mt-8 px-6 pt-[110px] sm:px-8" aria-labelledby="how-heading">
      <div className="mx-auto max-w-[1080px]">
        <div className="text-center">
          <div className="text-[11px] font-semibold tracking-[0.15em] text-muted-foreground uppercase">
            How it works
          </div>
          <h2 id="how-heading" className="mt-2.5 font-display text-[34px] font-bold tracking-tight">
            Five analyses, one plan
          </h2>
        </div>
        <div ref={ref} className="mt-10">
          {/* Desktop only: a rail above the four columns that fills step to step.
              Each segment runs from its dot to the next column's, which sits one
              column width plus the 18px gap away. */}
          <div aria-hidden className="mb-4 hidden grid-cols-4 gap-[18px] lg:grid">
            {STEPS.map(({ title }, index) => (
              <div key={title} className="relative h-2.5">
                {index < STEPS.length - 1 && (
                  <div className="absolute top-1/2 left-[29px] h-px w-[calc(100%+18px)] -translate-y-1/2 bg-border">
                    <div
                      className="h-full origin-left bg-foreground/50 transition-transform duration-500 ease-out"
                      style={{
                        transform: show ? "scaleX(1)" : "scaleX(0)",
                        transitionDelay: `${index * STEP_MS + 150}ms`,
                      }}
                    />
                  </div>
                )}
                <div
                  className="absolute top-0 left-6 size-2.5 rounded-full border-2 transition-colors duration-300"
                  style={{
                    borderColor: show ? "var(--foreground)" : "var(--border)",
                    backgroundColor: show ? "var(--foreground)" : "var(--background)",
                    transitionDelay: `${index * STEP_MS}ms`,
                  }}
                />
              </div>
            ))}
          </div>
          <ol className="grid grid-cols-1 gap-[18px] sm:grid-cols-2 lg:grid-cols-4">
            {STEPS.map(({ icon: Icon, tool, title, description }, index) => (
              <li
                key={title}
                data-shown={show}
                style={staggerDelay(index * STEP_MS)}
                className="reveal lift rounded-[20px] border bg-card p-6"
              >
                <div className="flex items-center justify-between">
                  <div className="flex size-11 items-center justify-center rounded-xl bg-secondary text-foreground">
                    <Icon className="size-[21px]" aria-hidden />
                  </div>
                  <span className="font-display text-sm font-bold text-muted-foreground">0{index + 1}</span>
                </div>
                <div className="mt-[18px] text-[11px] font-semibold tracking-[0.1em] text-muted-foreground uppercase">
                  {tool}
                </div>
                <h3 className="font-display mt-1 text-[19px] font-bold">{title}</h3>
                <p className="mt-2 text-sm leading-[1.55] text-muted-foreground">{description}</p>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  )
}
