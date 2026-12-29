import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react"
import {
  ArrowUp,
  BookOpen,
  Check,
  ChevronRight,
  CircleSlash,
  Copy,
  Gauge,
  ListChecks,
  MessagesSquare,
  Sparkles,
  X,
  Zap,
} from "lucide-react"

import { ApiError, askAboutReport } from "@/lib/api"
import {
  getScoreBand,
  provenanceChipClass,
  provenanceOf,
  scoreBandTextClass,
  severityChipClass,
} from "@/lib/score"
import type { ChatCitation, ChatMessage, Severity, StructuredAuditReport } from "@/types/audit"

// Must match report_chat.MAX_QUESTION_CHARS / MAX_HISTORY_MESSAGES.
const MAX_QUESTION_CHARS = 600
const MAX_HISTORY_MESSAGES = 10

type CategoryKey = "accessibility" | "seo" | "performance" | "copy" | "visual"

const CATEGORY_LABEL: Record<CategoryKey, string> = {
  accessibility: "Accessibility",
  seo: "SEO",
  performance: "Performance",
  copy: "Copy",
  visual: "Visual",
}

interface Turn extends ChatMessage {
  citations?: ChatCitation[]
  answerable?: boolean
}

/** Starter questions built from this report, so the first click asks something it can answer. */
function suggestionsFor(report: StructuredAuditReport): string[] {
  const scored = (Object.keys(CATEGORY_LABEL) as CategoryKey[])
    .map((key) => ({ key, score: report[key].score }))
    .filter((c): c is { key: CategoryKey; score: number } => typeof c.score === "number")
    .sort((a, b) => a.score - b.score)
  const lowest = scored[0]
  const top = report.action_plan?.[0]
  return [
    "What should I fix first?",
    lowest ? `Why is ${CATEGORY_LABEL[lowest.key]} ${Math.round(lowest.score)}?` : null,
    top ? `Explain “${top.title.length > 48 ? `${top.title.slice(0, 47)}…` : top.title}” for a developer` : null,
    "What didn't this audit check?",
  ].filter((s): s is string => s !== null)
}

// Markup the answer quotes (<ul>, <li class="x">) or backticked names. Shown as
// code so "<ul> and <ol> must only contain <li>" reads as tags, not prose.
const CODE_TOKEN = /(`[^`\n]+`|<\/?[a-z][a-z0-9-]*(?:\s[^<>\n]*)?>)/gi

function InlineText({ text }: { text: string }) {
  const parts = text.split(CODE_TOKEN)
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <code key={i} className="rounded-[5px] bg-secondary px-1 py-px font-mono text-[0.85em] break-all">
            {part.startsWith("`") ? part.slice(1, -1) : part}
          </code>
        ) : (
          part
        )
      )}
    </>
  )
}

const LIST_ITEM = /^\s*(?:[-•*]|\d+[.)])\s+/

/** Paragraphs and "- " lists, as the assistant is told to write. Rendered as text, never as HTML.
 *  A block can mix both ("Here are the deductions:" then the items), so lines are
 *  grouped into runs: consecutive list lines become one list, other lines one paragraph. */
function AnswerText({ text }: { text: string }) {
  const segments: { list: boolean; lines: string[] }[] = []
  for (const block of text.split(/\n\s*\n/)) {
    let current: { list: boolean; lines: string[] } | null = null
    for (const raw of block.split("\n")) {
      const line = raw.trim()
      if (!line) continue
      const list = LIST_ITEM.test(line)
      if (!current || current.list !== list) {
        current = { list, lines: [] }
        segments.push(current)
      }
      current.lines.push(list ? line.replace(LIST_ITEM, "") : line)
    }
  }
  return (
    <div className="flex flex-col gap-2">
      {segments.map((segment, i) =>
        segment.list ? (
          <ul key={i} className="flex list-disc flex-col gap-1.5 pl-5 marker:text-muted-foreground">
            {segment.lines.map((line, j) => (
              <li key={j}>
                <InlineText text={line} />
              </li>
            ))}
          </ul>
        ) : (
          <p key={i}>
            <InlineText text={segment.lines.join(" ")} />
          </p>
        )
      )}
    </div>
  )
}

/**
 * "Ask about this report": a docked, non-modal panel, so the dashboard stays
 * usable beside it and a citation can open the item it names. Answers come
 * from the signed report only (backend report_chat.py) and are labelled as
 * AI judgment, since that is what they are.
 */
export function ReportChat({
  report,
  onCite,
}: {
  report: StructuredAuditReport
  /** Show the cited item in the dashboard. */
  onCite: (citation: ChatCitation) => void
}) {
  const [open, setOpen] = useState(false)
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState("")
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const contextRef = useRef<{ context: string; signature: string } | null>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const launcherRef = useRef<HTMLButtonElement>(null)
  const logRef = useRef<HTMLDivElement>(null)
  const lastTurnRef = useRef<HTMLLIElement>(null)
  const suggestions = useMemo(() => suggestionsFor(report), [report])

  useEffect(() => {
    if (open) inputRef.current?.focus()
  }, [open])

  // A new answer scrolls to its first line, not its last: a long answer read
  // from the bottom up starts at its sources. Anything else follows the end.
  useEffect(() => {
    const log = logRef.current
    if (!log) return
    const last = turns[turns.length - 1]
    const el = lastTurnRef.current
    if (last?.role === "assistant" && el && !pending) {
      log.scrollTop += el.getBoundingClientRect().top - log.getBoundingClientRect().top - 12
    } else {
      log.scrollTop = log.scrollHeight
    }
  }, [turns, pending])

  function close() {
    setOpen(false)
    requestAnimationFrame(() => launcherRef.current?.focus())
  }

  async function ask(question: string) {
    const text = question.trim()
    if (!text || pending) return
    const history: Turn[] = [...turns, { role: "user", content: text }]
    setTurns(history)
    setDraft("")
    setError(null)
    setPending(true)
    try {
      const messages = history.slice(-MAX_HISTORY_MESSAGES).map(({ role, content }) => ({ role, content }))
      const saved = contextRef.current
      const reply = await askAboutReport(
        saved
          ? { context: saved.context, context_signature: saved.signature, messages }
          : { report, messages }
      )
      contextRef.current = { context: reply.context, signature: reply.context_signature }
      setTurns([
        ...history,
        { role: "assistant", content: reply.answer, citations: reply.citations, answerable: reply.answerable },
      ])
    } catch (err) {
      // Put the question back so it can be retried as it was.
      setTurns(turns)
      setDraft(text)
      setError(err instanceof ApiError ? err.message : "The question couldn't be sent.")
    } finally {
      setPending(false)
      requestAnimationFrame(() => inputRef.current?.focus())
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    void ask(draft)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void ask(draft)
    }
  }

  function cite(citation: ChatCitation) {
    onCite(citation)
    // On a phone the panel covers the page: get out of the way of what was opened.
    if (window.matchMedia("(max-width: 639px)").matches) setOpen(false)
  }

  if (!open) {
    return (
      <button
        ref={launcherRef}
        type="button"
        onClick={() => setOpen(true)}
        className="fixed right-4 bottom-4 z-40 flex items-center gap-2 rounded-full bg-ink px-4 py-3 text-sm font-semibold text-ink-foreground shadow-[0_12px_30px_-12px_rgba(20,22,28,0.6)] transition hover:-translate-y-0.5 print:hidden sm:right-6 sm:bottom-6"
      >
        <MessagesSquare className="size-4" aria-hidden />
        Ask about this report
      </button>
    )
  }

  return (
    <section
      aria-label="Ask about this report"
      onKeyDown={(event) => {
        if (event.key === "Escape") close()
      }}
      className="fixed inset-x-0 bottom-0 z-40 flex h-[85svh] flex-col rounded-t-[22px] border bg-card shadow-2xl animate-in fade-in slide-in-from-bottom-4 duration-200 print:hidden sm:inset-x-auto sm:right-6 sm:bottom-6 sm:h-[min(640px,calc(100svh-48px))] sm:w-[400px] sm:rounded-[22px]"
    >
      <header className="flex items-start justify-between gap-3 border-b px-5 py-4">
        <div>
          <h2 className="font-display text-base font-bold">Ask about this report</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Answers use this report only. Check them against the linked items.
          </p>
        </div>
        <button
          type="button"
          onClick={close}
          aria-label="Close the report assistant"
          className="-mr-1 rounded-full p-1.5 text-muted-foreground transition hover:bg-secondary hover:text-foreground"
        >
          <X className="size-4" aria-hidden />
        </button>
      </header>

      <div ref={logRef} role="log" aria-live="polite" aria-relevant="additions" className="flex-1 overflow-y-auto px-5 py-4">
        {turns.length === 0 && (
          <div>
            <p className="text-sm text-muted-foreground">
              Ask why a score is what it is, what to fix first, or what a finding means. It won't guess at
              anything the audit didn't measure.
            </p>
            <ul className="mt-4 flex flex-col gap-2">
              {suggestions.map((suggestion) => (
                <li key={suggestion}>
                  <button
                    type="button"
                    onClick={() => void ask(suggestion)}
                    className="w-full rounded-xl border bg-background px-3.5 py-2.5 text-left text-[13px] font-medium transition hover:border-foreground/20 hover:bg-secondary"
                  >
                    {suggestion}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <ol className="flex flex-col gap-5">
          {turns.map((turn, i) => {
            const isLast = i === turns.length - 1
            return turn.role === "user" ? (
              <li
                key={i}
                ref={isLast ? lastTurnRef : undefined}
                className="ml-10 self-end rounded-2xl rounded-br-md bg-ink px-3.5 py-2.5 text-[13.5px] leading-snug text-ink-foreground animate-in fade-in slide-in-from-bottom-1 duration-200"
              >
                <span className="sr-only">You asked: </span>
                {turn.content}
              </li>
            ) : (
              <li key={i} ref={isLast ? lastTurnRef : undefined} className="animate-in fade-in slide-in-from-bottom-1 duration-300">
                <AssistantMessage turn={turn} report={report} onCite={cite} />
              </li>
            )
          })}
        </ol>

        {pending && <TypingIndicator />}
      </div>

      <form onSubmit={handleSubmit} className="border-t p-3">
        {error && (
          <p role="alert" className="mb-2 px-1 text-xs text-destructive">
            {error}
          </p>
        )}
        <div className="flex items-end gap-2 rounded-2xl border bg-background p-1.5 pl-3.5 focus-within:border-foreground/30">
          <label htmlFor="report-chat-input" className="sr-only">
            Your question about this report
          </label>
          <textarea
            id="report-chat-input"
            ref={inputRef}
            rows={1}
            value={draft}
            maxLength={MAX_QUESTION_CHARS}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a question"
            className="max-h-28 min-h-[36px] flex-1 resize-none bg-transparent py-2 text-sm outline-none placeholder:text-muted-foreground"
          />
          <button
            type="submit"
            disabled={pending || !draft.trim()}
            aria-label="Send question"
            className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground transition hover:brightness-105 disabled:opacity-40"
          >
            <ArrowUp className="size-4" aria-hidden />
          </button>
        </div>
        {draft.length > MAX_QUESTION_CHARS - 100 && (
          <p className="mt-1 px-1 text-right text-[11px] text-muted-foreground">
            {draft.length} / {MAX_QUESTION_CHARS}
          </p>
        )}
      </form>
    </section>
  )
}

/** The sender line every answer carries: whose words, and that they're a model's. */
function AssistantMessage({
  turn,
  report,
  onCite,
}: {
  turn: Turn
  report: StructuredAuditReport
  onCite: (citation: ChatCitation) => void
}) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(turn.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch {
      // Clipboard can be blocked; the answer is still selectable.
    }
  }

  return (
    <article className="group/answer">
      <div className="flex items-center gap-2">
        <span className="flex size-6 shrink-0 items-center justify-center rounded-[7px] bg-primary" aria-hidden>
          <Zap className="size-3.5 text-primary-foreground" />
        </span>
        <span className="text-xs font-semibold">AuditPilot</span>
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2 py-[2px] text-[11px] font-semibold ${provenanceChipClass.judgment}`}
          title="Written by Gemini from this report. Check it against the linked items."
        >
          <Sparkles className="size-3" aria-hidden />
          AI judgment
        </span>
        <button
          type="button"
          onClick={() => void copy()}
          aria-label={copied ? "Answer copied" : "Copy answer"}
          className="ml-auto rounded-md p-1 text-muted-foreground opacity-60 transition hover:bg-secondary hover:text-foreground hover:opacity-100 focus-visible:opacity-100 group-hover/answer:opacity-100"
        >
          {copied ? <Check className="size-3.5" aria-hidden /> : <Copy className="size-3.5" aria-hidden />}
        </button>
      </div>

      <div className="mt-2 rounded-2xl rounded-tl-md border bg-background px-4 py-3 text-[13.5px] leading-[1.6]">
        {turn.answerable === false && (
          <div
            className={`mb-2 inline-flex items-center gap-1 rounded-full px-2 py-[2px] text-[11px] font-semibold ${provenanceChipClass.withheld}`}
          >
            <CircleSlash className="size-3" aria-hidden />
            Not in this report
          </div>
        )}
        <AnswerText text={turn.content} />
      </div>

      {turn.citations && turn.citations.length > 0 && (
        <SourceList citations={turn.citations} report={report} onCite={onCite} />
      )}
    </article>
  )
}

const SOURCES_SHOWN = 3

/** The report items an answer used, as rows that open them: footnotes, not tags. */
function SourceList({
  citations,
  report,
  onCite,
}: {
  citations: ChatCitation[]
  report: StructuredAuditReport
  onCite: (citation: ChatCitation) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const shown = expanded ? citations : citations.slice(0, SOURCES_SHOWN)
  const hidden = citations.length - shown.length

  return (
    <div className="mt-2.5">
      <div className="px-1 text-[11px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
        Based on {citations.length === 1 ? "1 report item" : `${citations.length} report items`}
      </div>
      <ul className="mt-1.5 flex flex-col gap-1">
        {shown.map((citation) => (
          <li key={citation.ref}>
            <button
              type="button"
              onClick={() => onCite(citation)}
              title={citation.label}
              className="group/source flex w-full min-w-0 items-center gap-2.5 rounded-xl border bg-card px-2.5 py-2 text-left transition hover:border-foreground/20 hover:bg-secondary"
            >
              <SourceMarker citation={citation} report={report} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[12.5px] font-medium">{citation.label}</span>
                <span className="block text-[11px] text-muted-foreground">{sourceKind(citation)}</span>
              </span>
              <ChevronRight
                className="size-3.5 shrink-0 text-muted-foreground transition-transform group-hover/source:translate-x-0.5"
                aria-hidden
              />
            </button>
          </li>
        ))}
      </ul>
      {hidden > 0 && (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="mt-1 px-1 text-xs font-semibold text-link hover:underline"
        >
          Show {hidden} more
        </button>
      )}
    </div>
  )
}

function sourceKind(citation: ChatCitation): string {
  switch (citation.kind) {
    case "action":
      return `Action ${citation.ref.slice(1)} in the plan`
    case "finding":
      return `${CATEGORY_LABEL[citation.category as CategoryKey] ?? "Report"} finding`
    case "category":
      return "Category score"
    default:
      return "How the audit ran"
  }
}

/** A leading marker drawn from the report itself: an action's rank, a finding's
 *  severity, a category's score. Looked up client-side; absent if not found. */
function SourceMarker({ citation, report }: { citation: ChatCitation; report: StructuredAuditReport }) {
  const box = "flex size-7 shrink-0 items-center justify-center rounded-lg text-[11px] font-bold"
  if (citation.kind === "action") {
    const action = report.action_plan?.[Number(citation.ref.slice(1)) - 1]
    const Icon = action && provenanceOf(action.detection) === "judgment" ? Sparkles : ListChecks
    return (
      <span className={`${box} bg-secondary text-foreground`} aria-hidden>
        {action ? citation.ref.slice(1) : <Icon className="size-3.5" />}
      </span>
    )
  }
  if (citation.kind === "finding") {
    const severity = findingSeverity(report, citation)
    return severity ? (
      <span className={`${box} ${severityChipClass[severity]}`} title={`${severity} severity`}>
        <span aria-hidden>{severity[0].toUpperCase()}</span>
        <span className="sr-only">{severity} severity</span>
      </span>
    ) : (
      <span className={`${box} bg-measured-bg text-measured`} aria-hidden>
        <Gauge className="size-3.5" />
      </span>
    )
  }
  if (citation.kind === "category") {
    const score = report[citation.category as CategoryKey]?.score
    return typeof score === "number" ? (
      <span className={`${box} bg-secondary font-display ${scoreBandTextClass[getScoreBand(score)]}`} aria-hidden>
        {Math.round(score)}
      </span>
    ) : (
      <span className={`${box} bg-withheld-bg text-withheld`} aria-hidden>
        <CircleSlash className="size-3.5" />
      </span>
    )
  }
  return (
    <span className={`${box} bg-secondary text-foreground`} aria-hidden>
      <BookOpen className="size-3.5" />
    </span>
  )
}

const SEVERITY_RANK: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 }

function findingSeverity(report: StructuredAuditReport, citation: ChatCitation): Severity | null {
  const category = report[citation.category as CategoryKey]
  const matches = category?.recommendations.filter((rec) => rec.title === citation.label) ?? []
  if (matches.length === 0) return null
  return matches.map((rec) => rec.severity).sort((a, b) => SEVERITY_RANK[a] - SEVERITY_RANK[b])[0]
}

function TypingIndicator() {
  return (
    <div className="mt-5 flex items-center gap-2" role="status">
      <span className="flex size-6 shrink-0 items-center justify-center rounded-[7px] bg-primary" aria-hidden>
        <Zap className="size-3.5 text-primary-foreground" />
      </span>
      <span className="flex items-center gap-1 rounded-2xl rounded-tl-md border bg-background px-3.5 py-3">
        {[0, 150, 300].map((delay) => (
          <span
            key={delay}
            className="size-1.5 animate-bounce rounded-full bg-muted-foreground/60"
            style={{ animationDelay: `${delay}ms` }}
            aria-hidden
          />
        ))}
        <span className="sr-only">Reading the report…</span>
      </span>
    </div>
  )
}
