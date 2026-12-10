import { useEffect, useRef } from "react"
import { ArrowRight, Check, Zap } from "lucide-react"

import { AuditUrlForm } from "@/components/landing/AuditUrlForm"
import { HowItWorks } from "@/components/landing/HowItWorks"
import { LandingFooter } from "@/components/landing/LandingFooter"
import { Principles } from "@/components/landing/Principles"
import { SampleReportPreview } from "@/components/landing/SampleReportPreview"
import { REPO_URL } from "@/components/landing/links"
import { warmUpApi } from "@/lib/api"
import { staggerDelay } from "@/lib/motion"

const FACTS = ["Free, no signup", "Real browser rendering", "WCAG 2.2 AA via axe-core", "Open source"]

export function UrlInputPage() {
  const heroInputRef = useRef<HTMLInputElement>(null)
  const heroSectionRef = useRef<HTMLElement>(null)

  useEffect(() => {
    warmUpApi()
  }, [])

  function focusHero() {
    heroSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "center" })
    heroInputRef.current?.focus({ preventScroll: true })
  }

  return (
    <div
      className="flex flex-col"
      style={{ background: "linear-gradient(180deg, #FAFAF9 0%, #F6F6F5 340px, #FFFFFF 720px)" }}
    >
      <header className="mx-auto flex w-full max-w-[1180px] items-center justify-between px-6 pt-7 sm:px-8">
        <a href="/" className="flex items-center gap-2.5" aria-label="AuditPilot home">
          <div className="flex size-[34px] shrink-0 items-center justify-center rounded-[9px] bg-primary">
            <Zap className="size-[17px] text-primary-foreground" aria-hidden />
          </div>
          <span className="font-display text-[17px] leading-none font-bold tracking-tight">AuditPilot</span>
        </a>
        <nav aria-label="Main" className="hidden items-center gap-7 sm:flex">
          <a href="#how-it-works" className="text-[13px] font-medium text-foreground/70 hover:text-foreground">
            How it works
          </a>
          <a href="#sample" className="text-[13px] font-medium text-foreground/70 hover:text-foreground">
            Sample report
          </a>
          <a
            href={REPO_URL}
            target="_blank"
            rel="noreferrer"
            className="text-[13px] font-medium text-foreground/70 hover:text-foreground"
          >
            GitHub
          </a>
        </nav>
      </header>

      <main>
        <section ref={heroSectionRef} className="px-6 pt-16 sm:px-8" aria-labelledby="hero-heading">
          <div className="mx-auto flex max-w-[820px] flex-col items-center text-center">
            <div className="hero-rise flex items-center gap-1.5 rounded-full border bg-card px-4 py-1.5 text-xs font-medium text-muted-foreground">
              Accessibility · SEO · Performance · Copy · Visual
            </div>

            <h1
              id="hero-heading"
              style={staggerDelay(70)}
              className="hero-slide mt-5 text-pretty font-display text-[2.5rem] leading-[1.08] font-bold tracking-tight sm:text-[3.6rem]"
            >
              A website audit that shows its working.
            </h1>

            <p style={staggerDelay(150)} className="hero-rise mx-auto mt-4 max-w-[58ch] text-base text-foreground/70 sm:text-lg">
              One report and a ranked action plan. Every score traces back to a measurement, and anything it
              couldn't observe is marked as not measured instead of guessed.
            </p>

            <div style={staggerDelay(230)} className="hero-rise flex w-full flex-col items-center">
              <AuditUrlForm ref={heroInputRef} />
            </div>

            <ul style={staggerDelay(310)} className="hero-rise mt-[18px] flex flex-wrap items-center justify-center gap-x-5 gap-y-2">
              {FACTS.map((label) => (
                <li key={label} className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
                  <Check className="size-3.5 text-link" strokeWidth={2.75} aria-hidden />
                  {label}
                </li>
              ))}
            </ul>
          </div>
        </section>

        <SampleReportPreview />
        <Principles />
        <HowItWorks />

        <section className="relative mt-[110px] overflow-hidden bg-ink px-6 py-16 text-center sm:px-8">
          <h2 className="relative font-display text-[2.2rem] leading-[1.1] font-bold tracking-tight text-ink-foreground">
            See what your page is really doing
          </h2>
          <p className="relative mt-3.5 text-base text-ink-muted">Free, no signup. You get the report and a PDF.</p>
          <button
            type="button"
            onClick={focusHero}
            className="group relative mt-7 inline-flex items-center gap-2.5 rounded-full bg-primary px-[30px] py-4 text-[15px] font-semibold text-primary-foreground transition hover:brightness-105 active:scale-[0.98]"
          >
            Audit a page
            <ArrowRight className="size-4 transition-transform group-hover:translate-x-1" aria-hidden />
          </button>
        </section>
      </main>

      <LandingFooter />
    </div>
  )
}
