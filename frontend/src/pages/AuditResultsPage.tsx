import { lazy, Suspense, useRef, useState } from "react"
import { ArrowLeft, Download, Loader2, Search, ScanSearch, SlidersHorizontal, Zap } from "lucide-react"
import { Navigate, useLocation, useNavigate } from "react-router-dom"

import { CopyReviewCard } from "@/components/audit/CopyReviewCard"
import { ExecutiveSummary } from "@/components/audit/ExecutiveSummary"
import { GroupedFindingsSection } from "@/components/audit/GroupedFindingsSection"
import { MethodologyPanel } from "@/components/audit/MethodologyPanel"
import { PerformanceSection } from "@/components/audit/PerformanceSection"
import { PrioritizedRecommendations } from "@/components/audit/PrioritizedRecommendations"
import { ReportChat } from "@/components/audit/ReportChat"
import { ResultsSidebar, type SectionId } from "@/components/audit/ResultsSidebar"
import { ResultsSubNav, type SubNavItem } from "@/components/audit/ResultsSubNav"
import { VisualReviewCard } from "@/components/audit/VisualReviewCard"
import { ApiError, downloadReportPdf } from "@/lib/api"
import { pageCaptureOf } from "@/lib/capture"
import { findingGroupAnchorId, groupFindingsByTitle, groupTotal } from "@/lib/issueText"
import { isCopyRawData, isVisualRawData } from "@/lib/rawData"
import { actionsOf } from "@/lib/summary"
import type { ChatCitation, StructuredAuditReport } from "@/types/audit"

interface LocationState {
  report: StructuredAuditReport
  url: string
}

function isLocationState(state: unknown): state is LocationState {
  if (!state || typeof state !== "object") return false
  const candidate = state as Partial<LocationState>
  return typeof candidate.url === "string" && !!candidate.report
}

function hostnameOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "")
  } catch {
    return url
  }
}

const SUB_NAV_TITLE: Record<SectionId, string> = {
  summary: "In this section",
  visual: "In this section",
  accessibility: "Issues in this section",
  seo: "Issues in this section",
  performance: "Issues in this section",
  copy: "In this section",
  charts: "In this section",
  actions: "Items in this list",
  methodology: "In this section",
}

/**
 * "Docs Layout" Results page: a compact shared header, a left rail that
 * switches which section is mounted (click-to-navigate, not scroll-spy —
 * only the active section exists in the DOM at a time), and a right rail of
 * jump links into whatever sub-blocks/issues that section actually has.
 */
// Recharts is most of the dashboard's weight and only this tab uses it.
const ChartsSection = lazy(() =>
  import("@/components/audit/ChartsSection").then((m) => ({ default: m.ChartsSection }))
)

export function AuditResultsPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const [active, setActive] = useState<SectionId>("summary")
  const [isDownloading, setIsDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const mainRef = useRef<HTMLElement>(null)

  if (!isLocationState(location.state)) {
    // Direct navigation/refresh with no audit data — nothing real to show.
    return <Navigate to="/" replace />
  }

  const { report, url } = location.state

  async function handleDownloadPdf() {
    setDownloadError(null)
    setIsDownloading(true)
    try {
      const blob = await downloadReportPdf(url, report)
      const objectUrl = URL.createObjectURL(blob)
      const link = document.createElement("a")
      link.href = objectUrl
      link.download = `auditpilot-${hostnameOf(url)}.pdf`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(objectUrl)
    } catch (err) {
      setDownloadError(err instanceof ApiError ? err.message : "Something went wrong generating the PDF.")
    } finally {
      setIsDownloading(false)
    }
  }

  const visualData = isVisualRawData(report.visual.raw_data) ? report.visual.raw_data : null
  const copyData = isCopyRawData(report.copy.raw_data) ? report.copy.raw_data : null
  // The capture and measured element boxes, for outlining findings on the page.
  const capture = pageCaptureOf(report)
  const perfRaw = report.performance.raw_data as { metrics?: object; opportunities?: unknown[] } | null

  function selectSection(id: SectionId) {
    setActive(id)
    window.scrollTo({ top: 0 })
    // Only the active section is mounted, so the content a keyboard or
    // screen-reader user was on has just been replaced: take focus to the new
    // section rather than leaving it on the sidebar with no announcement.
    requestAnimationFrame(() => mainRef.current?.focus({ preventScroll: true }))
  }

  /** Open what a chat answer cited: its section, then the item itself where it has an anchor. */
  function showCitation(citation: ChatCitation) {
    let section: SectionId = "summary"
    let anchor: string | null = null
    if (citation.kind === "action") {
      section = "actions"
      anchor = `action-${citation.ref.slice(1)}`
    } else if (citation.kind === "methodology") {
      section = "methodology"
    } else if (citation.category) {
      section = citation.category as SectionId
      if (citation.kind === "finding" && (section === "accessibility" || section === "seo")) {
        anchor = findingGroupAnchorId(section, citation.label)
      }
    }
    selectSection(section)
    if (!anchor) return
    const id = anchor
    // The section mounts on the next render; wait for it before scrolling.
    window.setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" }), 80)
  }

  const subItems: SubNavItem[] = (() => {
    switch (active) {
      case "summary":
        return [
          { id: "summary-health", label: "Overall health" },
          { id: "summary-messages", label: "What this means" },
          { id: "summary-top-issue", label: "Start here" },
          { id: "summary-also-fixing", label: "Then" },
          { id: "summary-strengths", label: "Key strengths" },
        ]
      case "visual":
        return [
          visualData && visualData.strengths.length > 0 ? { id: "visual-strengths", label: "Strengths" } : null,
          visualData && visualData.weaknesses.length > 0 ? { id: "visual-weaknesses", label: "Weaknesses" } : null,
          visualData && visualData.recommendations.length > 0
            ? { id: "visual-recommendations", label: "Recommendations" }
            : null,
        ].filter((item): item is SubNavItem => item !== null)
      case "accessibility":
        // Grouped by check (e.g. "Empty buttons · 8") rather than one entry
        // per raw finding — repeated findings share a title, so a naive
        // per-recommendation list would repeat "Empty Button" many times.
        return groupFindingsByTitle(report.accessibility.recommendations).map((group) => ({
          id: findingGroupAnchorId("accessibility", group.title),
          label: groupTotal(group) > 1 ? `${group.title} · ${groupTotal(group)}` : group.title,
        }))
      case "seo":
        // Same grouping as Accessibility — SEO's per-image/per-tag checks
        // (e.g. "Missing Alt Text") can also fire more than once per page.
        return groupFindingsByTitle(report.seo.recommendations).map((group) => ({
          id: findingGroupAnchorId("seo", group.title),
          label: groupTotal(group) > 1 ? `${group.title} · ${groupTotal(group)}` : group.title,
        }))
      case "performance":
        return [
          perfRaw?.metrics ? { id: "performance-metrics", label: "Measured metrics" } : null,
          perfRaw?.opportunities?.length ? { id: "performance-opportunities", label: "Opportunities" } : null,
          ...report.performance.recommendations.map((r, i) => ({ id: `performance-${i + 1}`, label: r.title })),
        ].filter((item): item is SubNavItem => item !== null)
      case "copy":
        return [
          copyData && copyData.strengths.length > 0 ? { id: "copy-strengths", label: "Strengths" } : null,
          copyData && copyData.weaknesses.length > 0 ? { id: "copy-weaknesses", label: "Weaknesses" } : null,
          copyData && copyData.recommendations.length > 0
            ? { id: "copy-recommendations", label: "Recommendations" }
            : null,
        ].filter((item): item is SubNavItem => item !== null)
      case "charts":
        return [
          { id: "chart-scores", label: "Category Scores" },
          { id: "chart-severity", label: "Issues by Severity" },
        ]
      case "actions":
        return actionsOf(report).map((action, i) => ({
          id: `action-${i + 1}`,
          label: `${i + 1} · ${action.title}`,
        }))
      case "methodology":
        return [
          { id: "methodology-run", label: "Run conditions" },
          { id: "methodology-scoring", label: "Scoring model" },
          { id: "methodology-coverage", label: "Coverage by category" },
          { id: "methodology-scope", label: "Scope limitations" },
        ]
      default:
        return []
    }
  })()

  return (
    <div
      className="min-h-svh print:block"
      style={{ background: "linear-gradient(180deg, #FAFAF9 0%, #F6F6F5 340px, #FFFFFF 720px)" }}
    >
      <header className="border-b px-5 py-4 print:hidden sm:px-8">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => navigate("/")}
            className="flex items-center gap-2.5 rounded-lg text-left transition-opacity hover:opacity-80"
            aria-label="Back to AuditPilot home"
          >
            <div className="flex size-8 shrink-0 items-center justify-center rounded-[9px] bg-primary">
              <Zap className="size-4 text-primary-foreground" />
            </div>
            <span className="font-display text-[17px] font-bold">AuditPilot</span>
            {/* The audited site is already in the page heading; on a phone the
                header needs the room for its two buttons. */}
            <span className="ml-1 hidden items-center gap-1.5 border-l pl-3.5 text-xs text-muted-foreground sm:flex">
              <ScanSearch className="size-2.5 opacity-60" />
              {hostnameOf(url)}
            </span>
          </button>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={handleDownloadPdf}
              disabled={isDownloading}
              className="flex items-center gap-1.5 rounded-full border px-3.5 py-2 text-xs font-semibold whitespace-nowrap text-foreground/80 transition hover:bg-secondary disabled:opacity-60 sm:px-4"
            >
              {isDownloading ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Download className="size-3.5" />
              )}
              {isDownloading ? (
                "Preparing…"
              ) : (
                <>
                  <span className="sm:hidden">PDF</span>
                  <span className="hidden sm:inline">Download PDF</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => navigate("/")}
              className="flex items-center gap-1.5 rounded-full bg-primary px-3.5 py-2 text-xs font-semibold whitespace-nowrap text-primary-foreground transition hover:brightness-105 sm:px-4"
            >
              <ArrowLeft className="size-3.5" />
              New audit
            </button>
          </div>
        </div>
        {downloadError && (
          <div className="mx-auto mt-2 max-w-[1440px] text-xs text-destructive">{downloadError}</div>
        )}
      </header>

      <div className="mx-auto grid max-w-[1440px] grid-cols-1 md:grid-cols-[220px_1fr] lg:grid-cols-[220px_1fr_220px]">
        <ResultsSidebar report={report} active={active} onSelect={selectSection} />

        <main ref={mainRef} tabIndex={-1} aria-label="Report section" className="min-w-0 px-5 py-10 outline-none sm:px-10 md:max-w-[820px] print:max-w-none print:px-0 print:py-0">
          {active === "summary" && (
            <ExecutiveSummary report={report} url={url} onViewActions={() => selectSection("actions")} />
          )}
          {active === "visual" && (
            <VisualReviewCard
              result={report.visual}
              screenshotViewportBase64={report.screenshot_viewport_base64}
              screenshotFullPageBase64={report.screenshot_full_page_base64}
              screenshotQuality={report.screenshot_quality}
            />
          )}
          {active === "accessibility" && (
            <GroupedFindingsSection
              id="accessibility"
              title="Accessibility"
              icon={<SlidersHorizontal className="size-4" />}
              result={report.accessibility}
              pageUrl={url}
              capture={capture}
            />
          )}
          {active === "seo" && (
            <GroupedFindingsSection
              id="seo"
              title="SEO"
              icon={<Search className="size-4" />}
              result={report.seo}
              pageUrl={url}
              capture={capture}
            />
          )}
          {active === "performance" && (
            <PerformanceSection result={report.performance} pageUrl={url} />
          )}
          {active === "copy" && <CopyReviewCard result={report.copy} />}
          {active === "charts" && (
            <Suspense fallback={<p className="text-sm text-muted-foreground">Loading charts…</p>}>
              <ChartsSection
                summary={report.summary}
                onSelectCategory={(category) => selectSection(category as SectionId)}
                onViewActions={() => selectSection("actions")}
              />
            </Suspense>
          )}
          {active === "actions" && <PrioritizedRecommendations report={report} />}
          {active === "methodology" && <MethodologyPanel report={report} />}
        </main>

        <ResultsSubNav title={SUB_NAV_TITLE[active]} items={subItems} />
      </div>

      <ReportChat report={report} onCite={showCitation} />
    </div>
  )
}
