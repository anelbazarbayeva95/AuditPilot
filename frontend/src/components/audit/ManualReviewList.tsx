import { CircleHelp, ExternalLink } from "lucide-react"

import type { ManualReviewItem } from "@/types/audit"

/**
 * Rules axe-core couldn't decide on this page (text over an image whose
 * contrast it can't measure, for example). Styled with the withheld slate,
 * never a severity colour: these are not failures and cost no points, and the
 * panel says so, but they also aren't passes — each needs a person to check.
 */
export function ManualReviewList({ items }: { items: ManualReviewItem[] }) {
  if (items.length === 0) return null
  return (
    <section className="mt-6" aria-labelledby="manual-review-heading">
      <h3 id="manual-review-heading" className="font-display text-base font-bold">
        Needs manual review
      </h3>
      <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
        {items.length === 1
          ? "The automated engine couldn't decide this rule on this page. It isn't counted as a failure and doesn't affect the score; it needs a person to check."
          : `The automated engine couldn't decide these ${items.length} rules on this page. They aren't counted as failures and don't affect the score; each needs a person to check.`}
      </p>
      <ul className="mt-3 flex flex-col gap-3">
        {items.map((item) => (
          <li
            key={item.rule_id}
            className="relative overflow-hidden rounded-[14px] border border-dashed bg-card p-4 pl-5 break-inside-avoid"
          >
            <div className="absolute inset-y-0 left-0 w-[4px] bg-withheld" />
            <div className="flex items-start justify-between gap-3">
              <span className="font-display text-[15px] font-bold">{item.title}</span>
              <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-withheld-bg px-2 py-0.5 text-[11px] font-semibold text-withheld">
                <CircleHelp className="size-3" aria-hidden="true" />
                Not decided
              </span>
            </div>
            {item.description && (
              <p className="mt-1.5 text-[13px] leading-relaxed text-foreground/75">{item.description}</p>
            )}
            {item.examples.length > 0 && (
              <ul className="mt-2 flex flex-col gap-1 text-[12px]">
                {item.examples.map((example, index) => (
                  <li key={index} className="rounded-md bg-secondary/50 px-2 py-1 font-mono break-words text-foreground/80">
                    {example}
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-muted-foreground">
              {item.element_count > 0 && (
                <span>
                  {item.element_count} element{item.element_count === 1 ? "" : "s"}
                  {item.element_count > item.examples.length && item.examples.length > 0 && `, ${item.examples.length} shown`}
                </span>
              )}
              {item.wcag_criterion && <span>{item.wcag_criterion}</span>}
              {item.help_url?.startsWith("https://") && (
                <a
                  href={item.help_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 font-semibold text-link underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                >
                  Rule reference
                  <ExternalLink className="size-3" aria-hidden="true" />
                  <span className="sr-only">(opens in a new tab)</span>
                </a>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
