import { useEffect, useState } from "react"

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
