import { useEffect, useRef, useState, type CSSProperties } from "react"

const QUERY = "(prefers-reduced-motion: reduce)"

/** True when the visitor has asked their OS for less motion. Animated
 *  flourishes (count-ups, the typewriter placeholder) check this and render
 *  their final state instead. CSS animations are covered globally in index.css. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () => typeof window !== "undefined" && window.matchMedia?.(QUERY).matches === true
  )

  useEffect(() => {
    const media = window.matchMedia?.(QUERY)
    if (!media) return
    const onChange = () => setReduced(media.matches)
    media.addEventListener("change", onChange)
    return () => media.removeEventListener("change", onChange)
  }, [])

  return reduced
}

/** Fires once the element scrolls into view, then stops observing. Without
 *  IntersectionObserver (old browsers, some test runners) it reports "in view"
 *  straight away, so nothing waits forever behind a reveal. */
export function useInView<T extends HTMLElement>(threshold = 0.2) {
  const ref = useRef<T | null>(null)
  const [inView, setInView] = useState(false)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (typeof IntersectionObserver === "undefined") {
      setInView(true)
      return
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          setInView(true)
          observer.disconnect()
        }
      },
      { threshold }
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [threshold])

  return [ref, inView] as const
}

/** Counts from 0 up to `target` once `active` turns true, easing out. Callers
 *  render the real value for assistive technology and hide this one, so a
 *  screen reader never reads a number mid-count. */
export function useCountUp(target: number, active: boolean, durationMs = 1100, delayMs = 0): number {
  const reduced = usePrefersReducedMotion()
  const [value, setValue] = useState(reduced ? target : 0)

  useEffect(() => {
    if (reduced) {
      setValue(target)
      return
    }
    if (!active) return
    let frame = 0
    const start = performance.now() + delayMs
    const tick = (now: number) => {
      const t = Math.min(1, Math.max(0, (now - start) / durationMs))
      const eased = 1 - Math.pow(1 - t, 3)
      setValue(Math.round(target * eased))
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target, active, durationMs, delayMs, reduced])

  return value
}

/** Inline style for a staggered entrance: index.css's `.hero-rise` and
 *  `.reveal` read the delay from `--d`. */
export function staggerDelay(ms: number): CSSProperties {
  return { "--d": `${ms}ms` } as CSSProperties
}
