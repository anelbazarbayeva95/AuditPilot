import { Calculator, EyeOff, Gauge, Sparkles } from "lucide-react"

import layersAvif720 from "@/assets/3d/evidence-layers-720.avif"
import layersAvif1440 from "@/assets/3d/evidence-layers-1440.avif"
import layersWebp720 from "@/assets/3d/evidence-layers-720.webp"
import layersWebp1440 from "@/assets/3d/evidence-layers-1440.webp"

import { staggerDelay, useInView, usePrefersReducedMotion } from "@/lib/motion"
import { provenanceChipClass } from "@/lib/score"

// The three kinds of claim the illustration shows, in the same order and
// colours as its cards. Each carries a word and an icon: never colour alone.
const LEGEND = [
  { icon: Gauge, label: "Measured", detail: "a test result", kind: "measured" as const },
  { icon: Sparkles, label: "AI judgment", detail: "Gemini's opinion", kind: "judgment" as const },
  { icon: EyeOff, label: "Withheld", detail: "not enough evidence", kind: "withheld" as const },
]

const PRINCIPLES = [
  {
    icon: Gauge,
    accent: "bg-measured-bg text-measured",
    title: "Tests and opinions are labelled",
    body: "A button with no label is a test result. “The headline is vague” is an opinion. Each finding says which one it is.",
  },
  {
    icon: EyeOff,
    accent: "bg-withheld-bg text-withheld",
    title: "No evidence, no score",
    body: "If the screenshot comes back blank, there's no visual score and the report says so. When axe-core can't decide, say on text over a gradient, it lists the element for you to check and leaves it out of the score.",
  },
  {
    icon: Calculator,
    accent: "bg-secondary text-foreground",
    title: "You can see the math",
    body: "python.org's accessibility score was 100 − 15 − 15 − 10 − 10 − 10 = 40: one deduction per failing rule, with the number of elements beside each. The report prints the weights too.",
  },
  {
    icon: Sparkles,
    accent: "bg-judgment-bg text-judgment",
    title: "Fixes come ranked",
    body: "If one change fixes both an accessibility and an SEO problem, it's listed once. Fixes are ordered by impact and effort, and speed fixes show the time Lighthouse says they'd save.",
  },
]

export function Principles() {
  const reducedMotion = usePrefersReducedMotion()
  const [ref, inView] = useInView<HTMLUListElement>()
  const [figureRef, figureInView] = useInView<HTMLElement>()
  const show = inView || reducedMotion
  const showFigure = figureInView || reducedMotion

  return (
    <section id="principles" className="scroll-mt-8 px-6 pt-[110px] sm:px-8" aria-labelledby="principles-heading">
      <div className="mx-auto max-w-[1080px]">
        <div className="grid items-center gap-8 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.15fr)] lg:gap-12">
          <div className="text-center lg:text-left">
            <div className="text-[11px] font-semibold tracking-[0.15em] text-muted-foreground uppercase">
              Why trust it
            </div>
            <h2 id="principles-heading" className="mt-2.5 font-display text-[34px] leading-[1.1] font-bold tracking-tight">
              Check the work yourself
            </h2>
            <p className="mx-auto mt-4 max-w-[46ch] text-[15px] leading-[1.6] text-muted-foreground lg:mx-0">
              Each finding points at the element on the page and says whether it was measured or is an AI opinion.
            </p>
            <ul className="mt-5 flex flex-wrap justify-center gap-2 lg:justify-start">
              {LEGEND.map(({ icon: Icon, label, detail, kind }) => (
                <li
                  key={kind}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[12.5px] font-semibold ${provenanceChipClass[kind]}`}
                >
                  <Icon className="size-3.5" aria-hidden />
                  {label}
                  <span className="font-normal opacity-80">{detail}</span>
                </li>
              ))}
            </ul>
          </div>

          {/* Rendered once in Blender (design/3d/evidence-layers.py) and shipped as
              a 12-26 KB AVIF: a WebGL scene would cost the page its own load time. */}
          <figure
            ref={figureRef}
            data-shown={showFigure}
            className="reveal mx-auto w-full max-w-[640px]"
          >
            <picture>
              <source
                type="image/avif"
                srcSet={`${layersAvif720} 720w, ${layersAvif1440} 1440w`}
                sizes="(min-width: 1024px) 600px, 92vw"
              />
              <source
                type="image/webp"
                srcSet={`${layersWebp720} 720w, ${layersWebp1440} 1440w`}
                sizes="(min-width: 1024px) 600px, 92vw"
              />
              <img
                src={layersWebp1440}
                width={1440}
                height={822}
                loading="lazy"
                decoding="async"
                alt="A web page with three report cards above it, each linked to a spot on the page: a measured finding on the button, an AI opinion on the headline, and a withheld result on an image."
                className="float-slow h-auto w-full"
              />
            </picture>
          </figure>
        </div>
        <ul ref={ref} className="mt-10 grid grid-cols-1 gap-[18px] sm:grid-cols-2">
          {PRINCIPLES.map(({ icon: Icon, accent, title, body }, index) => (
            <li
              key={title}
              data-shown={show}
              style={staggerDelay(index * 110)}
              className="reveal lift rounded-[20px] border bg-card p-7"
            >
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
