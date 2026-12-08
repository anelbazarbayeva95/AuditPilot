import { type FormEvent, forwardRef, useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { AlertCircle, ArrowRight, Globe, Loader2 } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ApiError, createReportJob } from "@/lib/api"
import { usePrefersReducedMotion } from "@/lib/motion"

/** Normalizes user input into a fully-qualified URL, or returns null if invalid. */
function normalizeUrl(raw: string): string | null {
  const trimmed = raw.trim()
  if (!trimmed) return null

  const candidate = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`

  try {
    const parsed = new URL(candidate)
    if (!parsed.hostname.includes(".")) return null
    return parsed.toString()
  } catch {
    return null
  }
}

const DEMO_URL = "https://yourwebsite.com/"

// Sites that loaded for an automated browser in the axe-core evaluation
// (eval/results). Big retail sites often answer headless browsers with 403.
const TRY_DOMAINS = ["python.org", "gov.uk", "mozilla.org"]

/** Loops a type-then-delete effect over `fullText`. Only ever an animated
 *  placeholder overlay, never the real input value. */
function useTypewriter(fullText: string, active: boolean) {
  const [chars, setChars] = useState(0)

  useEffect(() => {
    if (!active) return
    let dir: 1 | 0 | -1 = 1
    let pauseTimeout: ReturnType<typeof setTimeout> | undefined

    const interval = setInterval(() => {
      setChars((c) => {
        if (dir === 1) {
          if (c < fullText.length) return c + 1
          dir = 0
          pauseTimeout = setTimeout(() => {
            dir = -1
          }, 10000)
          return c
        }
        if (dir === -1) {
          if (c > 0) return c - 1
          dir = 1
          return c
        }
        return c
      })
    }, 130)

    return () => {
      clearInterval(interval)
      if (pauseTimeout) clearTimeout(pauseTimeout)
    }
  }, [fullText, active])

  return active ? fullText.slice(0, chars) : fullText
}

export const AuditUrlForm = forwardRef<HTMLInputElement>(function AuditUrlForm(_props, inputRef) {
  const navigate = useNavigate()
  const reducedMotion = usePrefersReducedMotion()
  const [url, setUrl] = useState("")
  const [isFocused, setIsFocused] = useState(false)
  const [validationError, setValidationError] = useState<string | null>(null)
  const [apiError, setApiError] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(false)

  const typedUrl = useTypewriter(DEMO_URL, !reducedMotion)
  const showTypedOverlay = !isFocused && url.length === 0

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setApiError(null)

    const normalized = normalizeUrl(url)
    if (!normalized) {
      setValidationError("Enter a valid website address, for example example.com")
      return
    }
    setValidationError(null)
    setIsLoading(true)

    try {
      const jobId = await createReportJob(normalized)
      navigate("/progress", { state: { jobId, url: normalized } })
    } catch (err) {
      setApiError(
        err instanceof ApiError ? err.message : "Something went wrong starting this audit. Please try again."
      )
      setIsLoading(false)
    }
  }

  function fillTryDomain(domain: string) {
    setUrl(domain)
    setValidationError(null)
    if (inputRef && typeof inputRef !== "function") inputRef.current?.focus()
  }

  return (
    <>
      <form onSubmit={handleSubmit} className="mt-8 w-full max-w-lg" noValidate>
        <div className="flex flex-col gap-2 rounded-2xl border bg-card p-2 shadow-xs sm:flex-row sm:items-center sm:gap-2.5 sm:rounded-full sm:py-2 sm:pr-2 sm:pl-5">
          <div className="relative flex flex-1 items-center gap-2.5 px-3 sm:px-0">
            <Globe className="size-[18px] shrink-0 text-muted-foreground" aria-hidden />
            <div className="relative flex-1">
              <Input
                ref={inputRef}
                type="text"
                inputMode="url"
                autoComplete="url"
                value={url}
                disabled={isLoading}
                onChange={(event) => setUrl(event.target.value)}
                onFocus={() => setIsFocused(true)}
                onBlur={() => setIsFocused(false)}
                aria-invalid={validationError ? true : undefined}
                aria-describedby={validationError ? "url-error" : undefined}
                aria-label="Website address to audit"
                className="h-11 flex-1 border-none bg-transparent p-0 text-base shadow-none focus-visible:ring-0"
              />
              {showTypedOverlay && (
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-0 flex items-center text-base text-muted-foreground"
                >
                  {typedUrl}
                  {!reducedMotion && <span className="animate-pulse">|</span>}
                </div>
              )}
            </div>
          </div>
          <Button
            type="submit"
            size="lg"
            disabled={isLoading}
            className="h-[46px] w-full text-[14px] sm:w-auto sm:shrink-0"
          >
            {isLoading ? (
              <>
                <Loader2 className="size-4 animate-spin" aria-hidden />
                Starting audit…
              </>
            ) : (
              <>
                Audit this page
                <ArrowRight className="size-[15px]" aria-hidden />
              </>
            )}
          </Button>
        </div>

        {validationError && (
          <p id="url-error" role="alert" className="mt-3 text-sm text-destructive">
            {validationError}
          </p>
        )}

        {apiError && (
          <Alert variant="destructive" className="mt-3 text-left" role="alert">
            <AlertCircle />
            <AlertTitle>The audit couldn't start</AlertTitle>
            <AlertDescription>{apiError}</AlertDescription>
          </Alert>
        )}
      </form>

      <div className="mt-[22px] flex flex-wrap items-center justify-center gap-2.5">
        <span className="text-[13px] text-muted-foreground">Try:</span>
        {TRY_DOMAINS.map((domain) => (
          <button
            key={domain}
            type="button"
            onClick={() => fillTryDomain(domain)}
            className="rounded-full border bg-card px-3.5 py-[7px] text-[13px] font-semibold transition-colors hover:border-[#DEDED8] hover:bg-[#F2F1EB]"
          >
            {domain}
          </button>
        ))}
      </div>
    </>
  )
})
