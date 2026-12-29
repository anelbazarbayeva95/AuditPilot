import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react"
import { ArrowUp, CircleSlash, Loader2, MessagesSquare, Sparkles, X } from "lucide-react"

import { ApiError, askAboutReport } from "@/lib/api"
import { provenanceChipClass } from "@/lib/score"
import type { ChatCitation, ChatMessage, StructuredAuditReport } from "@/types/audit"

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
          <ul key={i} className="flex list-disc flex-col gap-1 pl-5">
            {segment.lines.map((line, j) => (
              <li key={j}>{line}</li>
            ))}
          </ul>
        ) : (
          <p key={i}>{segment.lines.join(" ")}</p>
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
  const logEndRef = useRef<HTMLDivElement>(null)
  const suggestions = useMemo(() => suggestionsFor(report), [report])

  useEffect(() => {
    if (open) inputRef.current?.focus()
  }, [open])

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ block: "end" })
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

      <div role="log" aria-live="polite" aria-relevant="additions" className="flex-1 overflow-y-auto px-5 py-4">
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

        <ol className="flex flex-col gap-4">
          {turns.map((turn, i) =>
            turn.role === "user" ? (
              <li key={i} className="ml-8 self-end rounded-2xl rounded-br-md bg-secondary px-3.5 py-2.5 text-sm">
                <span className="sr-only">You asked: </span>
                {turn.content}
              </li>
            ) : (
              <li key={i} className="mr-4 text-sm leading-relaxed">
                <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-[2px] text-[11px] font-semibold ${provenanceChipClass.judgment}`}
                  >
                    <Sparkles className="size-3" aria-hidden />
                    AI judgment
                  </span>
                  {turn.answerable === false && (
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-[2px] text-[11px] font-semibold ${provenanceChipClass.withheld}`}
                    >
                      <CircleSlash className="size-3" aria-hidden />
                      Not in this report
                    </span>
                  )}
                </div>
                <AnswerText text={turn.content} />
                {turn.citations && turn.citations.length > 0 && (
                  <div className="mt-2.5">
                    <div className="text-[11px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
                      Based on
                    </div>
                    <ul className="mt-1.5 flex min-w-0 flex-wrap gap-1.5">
                      {turn.citations.map((citation) => (
                        <li key={citation.ref} className="max-w-full min-w-0">
                          <button
                            type="button"
                            onClick={() => cite(citation)}
                            className="block max-w-full truncate rounded-full border px-2.5 py-1 text-left text-xs font-medium text-link transition hover:bg-secondary"
                            title={citation.label}
                          >
                            {citationText(citation)}
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </li>
            )
          )}
        </ol>

        {pending && (
          <p className="mt-4 flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" aria-hidden />
            Reading the report…
          </p>
        )}
        <div ref={logEndRef} />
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

function citationText(citation: ChatCitation): string {
  if (citation.kind === "action") return `Action ${citation.ref.slice(1)} · ${citation.label}`
  if (citation.kind === "finding" && citation.category) {
    return `${CATEGORY_LABEL[citation.category as CategoryKey] ?? citation.category} · ${citation.label}`
  }
  return citation.label
}
