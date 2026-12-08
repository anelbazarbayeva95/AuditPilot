import { Calculator, EyeOff, Gauge, Sparkles } from "lucide-react"

const PRINCIPLES = [
  {
    icon: Gauge,
    accent: "bg-measured-bg text-measured",
    title: "Measured and judged, labelled apart",
    body: "A missing label is a measurement. “The headline is vague” is a model's opinion. Every finding says which it is, so you know what to double-check.",
  },
  {
    icon: EyeOff,
    accent: "bg-withheld-bg text-withheld",
    title: "It declines to guess",
    body: "If the screenshot comes back blank, the visual score is withheld and the report says why. Elements hidden from screen readers aren't flagged as accessibility failures.",
  },
  {
    icon: Calculator,
    accent: "bg-secondary text-foreground",
    title: "Every score shows its arithmetic",
    body: "“100 − 3 buttons with no name × 10 = 70.” Category weights, deductions and caps are printed in the report, not hidden in code.",
  },
  {
    icon: Sparkles,
    accent: "bg-judgment-bg text-judgment",
    title: "A plan, not a pile of findings",
    body: "One fix that closes an accessibility and an SEO finding appears once. Actions are ranked by impact and effort, with Lighthouse's measured savings attached.",
  },
]

export function Principles() {
  return (
    <section id="principles" className="scroll-mt-8 px-6 pt-[110px] sm:px-8" aria-labelledby="principles-heading">
      <div className="mx-auto max-w-[1080px]">
        <div className="text-center">
          <div className="text-[11px] font-semibold tracking-[0.15em] text-muted-foreground uppercase">
            Why trust it
          </div>
          <h2 id="principles-heading" className="mt-2.5 font-display text-[34px] font-bold tracking-tight">
            Built to be checked, not believed
          </h2>
        </div>
        <ul className="mt-10 grid grid-cols-1 gap-[18px] sm:grid-cols-2">
          {PRINCIPLES.map(({ icon: Icon, accent, title, body }) => (
            <li key={title} className="rounded-[20px] border bg-card p-7">
              <div className={`flex size-10 items-center justify-center rounded-xl ${accent}`}>
                <Icon className="size-5" aria-hidden />
              </div>
              <h3 className="font-display mt-4 text-[19px] font-bold">{title}</h3>
              <p className="mt-2 text-[15px] leading-[1.6] text-muted-foreground">{body}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}
