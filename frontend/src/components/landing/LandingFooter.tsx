import { Zap } from "lucide-react"

import { AUTHOR_URL, REPO_URL, SAMPLE_REPORT_URL } from "./links"

export function LandingFooter() {
  return (
    <footer className="px-6 py-12 sm:px-8">
      <div className="mx-auto flex max-w-[1080px] flex-col gap-8 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <div className="flex size-[26px] items-center justify-center rounded-lg bg-primary">
              <Zap className="size-3.5 text-primary-foreground" aria-hidden />
            </div>
            <span className="font-display text-lg font-bold">AuditPilot</span>
          </div>
          <p className="mt-3 max-w-[34ch] text-[13px] leading-relaxed text-muted-foreground">
            Website audits where every score traces back to a measurement, or says it couldn't be measured.
          </p>
        </div>
        <nav aria-label="Footer" className="flex flex-wrap gap-x-5 gap-y-2 text-[13px] font-medium">
          <a href="#how-it-works" className="text-foreground/70 hover:text-foreground">
            How it works
          </a>
          <a href={SAMPLE_REPORT_URL} target="_blank" rel="noreferrer" className="text-foreground/70 hover:text-foreground">
            Sample report
          </a>
          <a href={REPO_URL} target="_blank" rel="noreferrer" className="text-foreground/70 hover:text-foreground">
            Source on GitHub
          </a>
        </nav>
      </div>
      <div className="mx-auto mt-8 flex max-w-[1080px] flex-wrap justify-between gap-2 border-t pt-6 text-[12px] text-muted-foreground">
        <span>
          Built by{" "}
          <a href={AUTHOR_URL} target="_blank" rel="noreferrer" className="font-medium text-foreground/80 hover:underline">
            Anel Bazarbayeva
          </a>
        </span>
        <span>MIT licensed</span>
      </div>
    </footer>
  )
}
