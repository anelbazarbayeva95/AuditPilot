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
  { icon: Gauge, label: "Measured", detail: "on the button", kind: "measured" as const },
  { icon: Sparkles, label: "AI judgment", detail: "on the headline", kind: "judgment" as const },
  { icon: EyeOff, label: "Withheld", detail: "on an image it couldn't see", kind: "withheld" as const },
]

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
    body: "If the screenshot comes back blank, the visual score is withheld and the report says why. Elements axe-core can't decide, like text over a gradient, are listed for a person to check and never scored.",
  },
  {
    icon: Calculator,
    accent: "bg-secondary text-foreground",
    title: "Every score shows its arithmetic",
    body: "python.org's accessibility score: 100 − 15 − 15 − 10 − 10 − 10 = 40, one deduction per failing rule, each printed with its element count. Weights and caps are in the report too, not hidden in code.",
  },
  {
    icon: Sparkles,
    accent: "bg-judgment-bg text-judgment",
    title: "A plan, not a pile of findings",
    body: "One fix that closes an accessibility and an SEO finding appears once. Actions are ranked by impact and effort, with Lighthouse's measured savings attached.",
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
              Built to be checked, not believed
            </h2>
            <p className="mx-auto mt-4 max-w-[46ch] text-[15px] leading-[1.6] text-muted-foreground lg:mx-0">
              Every finding is tied to the element it's about, and says what kind of claim it is.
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
                alt="A web page with three report cards floating above it, each tied by a thread to what it describes: a measured finding on the button, an AI judgment on the headline, and a withheld verdict on an image."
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
