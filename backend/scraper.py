"""
Website scraper.

Uses Playwright (headless Chromium) to render a target URL and extract
structured page data: title, meta description, headings, images, buttons,
and links. This module is intentionally standalone (no Gemini, no agents): it
renders the page once, and every analysis agent reads the result.
"""

from __future__ import annotations

import logging

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from axe_runner import AxeError, run_axe
from browser_defaults import DESKTOP_LOCALE, DESKTOP_USER_AGENT, DESKTOP_VIEWPORT
from models.schemas import ButtonData, ImageData, InputData, LinkData, ScrapedPageData
from url_safety import UnsafeURLError, ensure_public_url, guard_browser_context

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_MS = 30_000
# Upper bound on waiting for the network to go quiet after DOMContentLoaded.
SETTLE_TIMEOUT_MS = 5_000
# What Methodology prints as the page-load condition; keep in step with _settle().
SCRAPER_WAIT_UNTIL = "DOMContentLoaded, then network idle (up to 5 s) and webfonts loaded"

_BUTTON_SELECTOR = "button, input[type='button'], input[type='submit'], [role='button']"
_INPUT_SELECTOR = (
    "input:not([type='hidden']):not([type='submit']):not([type='button']):not([type='reset']), "
    "textarea, select"
)

# Attaches two small helpers to `window` before extraction: a real CSS
# selector computed from actual DOM structure (id if present, else a
# positional nth-of-type path up a few ancestors — never a guess, always
# derived from the live page), and the nearest real landmark ancestor
# (Header/Navigation/Footer/Main content). Defined once via page.evaluate()
# so every eval_on_selector_all() call below can reuse them instead of
# duplicating the logic per element type.
_ELEMENT_HELPERS_SCRIPT = """
() => {
    window.__auditpilot__ = {
        computeSelector(el) {
            if (el.id) return '#' + CSS.escape(el.id);
            const parts = [];
            let node = el;
            let depth = 0;
            while (node && node.nodeType === 1 && depth < 4) {
                if (node.id) {
                    parts.unshift('#' + CSS.escape(node.id));
                    break;
                }
                let piece = node.tagName.toLowerCase();
                if (node.parentElement) {
                    const siblings = Array.from(node.parentElement.children).filter(
                        (sib) => sib.tagName === node.tagName
                    );
                    if (siblings.length > 1) {
                        piece += `:nth-of-type(${siblings.indexOf(node) + 1})`;
                    }
                }
                parts.unshift(piece);
                node = node.parentElement;
                depth += 1;
            }
            return parts.join(' > ');
        },
        // innerText, not textContent: textContent concatenates every
        // descendant text node with no separator, so a heading split across
        // two spans comes back as one run-together word ("KYLIAN
        // MBAPPEMERCURIAL SUPERFLY"). innerText respects rendering, and the
        // whitespace collapse then flattens the line breaks it introduces.
        visibleText(el) {
            const raw = (el.innerText || el.textContent || '');
            return raw.replace(/\\s+/g, ' ').trim();
        },
        domExcerpt(el, limit = 220) {
            const html = (el.outerHTML || '').replace(/\\s+/g, ' ').trim();
            return html.length > limit ? html.slice(0, limit - 1) + '\\u2026' : html;
        },
        // The part of name-from-content that innerText misses: a button whose
        // only content is an icon is named by that icon's aria-label, alt, or
        // SVG <title> (usa.gov's search button is <button><img alt="Search">).
        // Icons hidden from assistive technology (aria-hidden="true", the
        // usual way to mark a decorative icon) contribute nothing, as in the
        // browser. Nested sources are counted once, from the outermost.
        nameFromIcons(el) {
            const parts = [];
            const used = [];
            for (const node of el.querySelectorAll('[aria-label], img[alt], svg, [role="img"]')) {
                if (used.some((u) => u.contains(node))) continue;
                if (window.__auditpilot__.hiddenFromAT(node)) continue;
                let text = (node.getAttribute('aria-label') || '').trim();
                if (!text && node.tagName.toLowerCase() === 'img') {
                    text = (node.getAttribute('alt') || '').trim();
                }
                if (!text && node.tagName.toLowerCase() === 'svg') {
                    const title = node.querySelector('title');
                    text = title ? (title.textContent || '').replace(/\\s+/g, ' ').trim() : '';
                }
                if (text) {
                    parts.push(text);
                    used.push(node);
                }
            }
            return parts.join(' ').trim();
        },
        // Accessible name in the real precedence order the browser uses:
        // aria-labelledby > aria-label > content > value > title. The old
        // check only looked at content/value/aria-label, so a button named
        // solely by aria-labelledby or title was reported as nameless when it
        // isn't.
        accessibleName(el) {
            const labelledby = (el.getAttribute('aria-labelledby') || '').trim();
            if (labelledby) {
                const text = labelledby
                    .split(/\\s+/)
                    .map((id) => {
                        try {
                            const ref = document.getElementById(id);
                            return ref ? window.__auditpilot__.visibleText(ref) : '';
                        } catch (err) { return ''; }
                    })
                    .filter(Boolean)
                    .join(' ')
                    .trim();
                if (text) return {name: text, source: 'aria-labelledby'};
            }
            const ariaLabel = (el.getAttribute('aria-label') || '').trim();
            if (ariaLabel) return {name: ariaLabel, source: 'aria-label'};
            const content = window.__auditpilot__.visibleText(el);
            if (content) return {name: content, source: 'content'};
            const iconName = window.__auditpilot__.nameFromIcons(el);
            if (iconName) return {name: iconName, source: 'content'};
            const value = (el.value || '').trim();
            if (value) return {name: value, source: 'value'};
            const title = (el.getAttribute('title') || '').trim();
            if (title) return {name: title, source: 'title'};
            return {name: '', source: 'none'};
        },
        // Hidden from assistive technology, using the same notion of hidden
        // as axe-core: not rendered (display:none on it or an ancestor, a
        // closed <details>, content-visibility:hidden), visibility:hidden,
        // or inside aria-hidden="true" / inert. A screen reader never meets
        // such an element, so the accessibility checks skip it. Off-screen
        // "visually hidden" text and opacity:0 are NOT hidden: screen
        // readers still read both.
        hiddenFromAT(el) {
            if (el.closest('[aria-hidden="true"], [inert]')) return true;
            if (typeof el.checkVisibility === 'function') {
                return !el.checkVisibility({
                    contentVisibilityAuto: false,
                    visibilityProperty: true,
                    checkVisibilityCSS: true,
                });
            }
            for (let node = el; node; node = node.parentElement) {
                if (getComputedStyle(node).display === 'none') return true;
            }
            return getComputedStyle(el).visibility === 'hidden';
        },
        computeSection(el) {
            const landmark = el.closest(
                'header, nav, footer, main, [role="banner"], [role="navigation"], '
                + '[role="contentinfo"], [role="main"]'
            );
            if (!landmark) return null;
            const role = landmark.getAttribute('role');
            const roleMap = { banner: 'Header', navigation: 'Navigation', contentinfo: 'Footer', main: 'Main content' };
            if (role && roleMap[role]) return roleMap[role];
            const tagMap = { header: 'Header', nav: 'Navigation', footer: 'Footer', main: 'Main content' };
            return tagMap[landmark.tagName.toLowerCase()] || null;
        },
    };
}
"""


class ScraperError(Exception):
    """Raised when a page cannot be reached, loaded, or parsed."""


async def scrape_website(url: str, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> ScrapedPageData:
    """Render `url` in a headless browser and extract structured page data.

    Args:
        url: Fully-qualified URL to scrape (validated upstream via Pydantic HttpUrl).
        timeout_ms: Navigation timeout in milliseconds.

    Returns:
        A populated ScrapedPageData instance.

    Raises:
        ScraperError: if the page cannot be reached, times out, returns an
            HTTP error status, or fails to parse for any other reason. Also
            raised (rather than a separate exception type) when the URL
            resolves to a non-public address, so every existing caller's
            error handling covers this without changes.
    """
    try:
        await ensure_public_url(url)
    except UnsafeURLError as exc:
        raise ScraperError(str(exc)) from exc

    browser = None
    try:
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(headless=True)
            except PlaywrightError as exc:
                raise ScraperError(f"Failed to launch browser: {exc}") from exc

            # A real desktop UA/locale/viewport instead of Playwright's default
            # headless fingerprint — some sites (e.g. dyson.com) 403 outright
            # on the default "HeadlessChrome" identity. See browser_defaults.py.
            context = await browser.new_context(
                user_agent=DESKTOP_USER_AGENT,
                locale=DESKTOP_LOCALE,
                viewport=DESKTOP_VIEWPORT,
            )
            # Every request this browser makes (redirects, sub-resources) is
            # checked against the same public-address rule as the audit URL.
            await guard_browser_context(context)
            page = await context.new_page()
            page.set_default_timeout(timeout_ms)

            try:
                response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except PlaywrightTimeoutError as exc:
                raise ScraperError(f"Timed out loading '{url}' after {timeout_ms}ms") from exc
            except PlaywrightError as exc:
                if "ERR_BLOCKED_BY_CLIENT" in str(exc):
                    raise ScraperError(
                        "The page redirected to a private or internal network address, "
                        "so it can't be audited"
                    ) from exc
                raise ScraperError(f"Failed to load '{url}': {exc}") from exc

            if response is not None and response.status >= 400:
                raise ScraperError(f"'{url}' responded with HTTP {response.status}")

            return await read_loaded_page(page, url, response)
    except ScraperError:
        raise
    except Exception as exc:  # noqa: BLE001 - normalize any unexpected failure
        raise ScraperError(f"Unexpected error scraping '{url}': {exc}") from exc
    finally:
        if browser is not None:
            await browser.close()


async def read_loaded_page(page, url: str, response=None) -> ScrapedPageData:
    """Everything the audit reads from a page that has already been navigated to.

    Waits for it to settle, extracts the DOM data, then runs axe-core on the
    same page. Split out of `scrape_website` so the evaluation harness
    (`eval/run_sites.py`) runs exactly this sequence rather than a copy of it.
    """
    await _settle(page)

    # Recorded for the report's Methodology section: which URL was actually
    # audited (redirects are common and change what "the page" means) and
    # what it responded with.
    page_data = await _extract_page_data(
        page,
        url,
        final_url=response.url if response is not None else None,
        http_status=response.status if response is not None else None,
    )
    # Same page, same moment as the extraction above, so axe-core's findings
    # and the rest of the report describe one DOM. A failure here is recorded,
    # not raised: the other categories still stand, and the Accessibility
    # agent reports that it couldn't run.
    try:
        page_data.axe = await run_axe(page)
    except AxeError as exc:
        logger.warning("scraper.axe_failed url=%s error=%s", url, exc)
        page_data.axe_error = str(exc)
    return page_data


async def _settle(page) -> None:
    """Let the page finish what it does right after DOMContentLoaded.

    Client-rendered content, late stylesheets and webfonts change both what
    the page says and how it looks, and axe-core's contrast checks read the
    computed colours. Best-effort and bounded: a page that never goes
    network-idle (analytics beacons, open sockets) is normal, not an error.
    """
    try:
        await page.wait_for_load_state("networkidle", timeout=SETTLE_TIMEOUT_MS)
    except Exception:  # noqa: BLE001 - a chatty page never goes idle
        pass
    try:
        await page.evaluate(
            """async () => {
                if (document.fonts && document.fonts.ready) {
                    await Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 2000))]);
                }
            }"""
        )
    except Exception:  # noqa: BLE001
        pass


async def _extract_page_data(
    page,
    url: str,
    final_url: str | None = None,
    http_status: int | None = None,
) -> ScrapedPageData:
    """Pull structured content out of an already-loaded Playwright page."""

    await page.evaluate(_ELEMENT_HELPERS_SCRIPT)

    title = await page.title()

    meta_description = None
    meta_el = await page.query_selector("meta[name='description']")
    if meta_el is not None:
        meta_description = await meta_el.get_attribute("content")

    raw_h1s = await page.eval_on_selector_all(
        "h1",
        """els => els.map(e => ({
            text: window.__auditpilot__.visibleText(e),
            hidden: window.__auditpilot__.hiddenFromAT(e),
        })).filter(h => h.text)""",
    )
    h1_tags = [h["text"] for h in raw_h1s]
    hidden_h1_tags = [h["text"] for h in raw_h1s if h["hidden"]]
    h2_tags = await page.eval_on_selector_all(
        "h2", "els => els.map(e => window.__auditpilot__.visibleText(e)).filter(Boolean)"
    )

    # Note: alt is left as returned by getAttribute — `None` means the attribute
    # is absent entirely (a real accessibility problem), while `""` means
    # alt="" is present (valid for intentionally decorative images). Collapsing
    # these would make "missing alt text" checks unreliable.
    raw_images = await page.eval_on_selector_all(
        "img",
        """els => els.map(e => ({
            src: e.src || e.getAttribute('src') || '',
            alt: e.getAttribute('alt'),
            width: e.naturalWidth || null,
            height: e.naturalHeight || null,
            selector: window.__auditpilot__.computeSelector(e),
            section: window.__auditpilot__.computeSection(e),
            dom_excerpt: window.__auditpilot__.domExcerpt(e),
            hidden_from_at: window.__auditpilot__.hiddenFromAT(e),
        }))""",
    )
    images = [
        ImageData(
            src=img["src"],
            alt=img["alt"],
            width=img["width"],
            height=img["height"],
            selector=img["selector"],
            section=img["section"],
            dom_excerpt=img.get("dom_excerpt"),
            hidden_from_at=img.get("hidden_from_at"),
        )
        for img in raw_images
        if img["src"]
    ]

    # Empty-text buttons are intentionally kept (not filtered out) — a button
    # with no accessible name is exactly what the accessibility agent needs
    # to flag.
    raw_buttons = await page.eval_on_selector_all(
        _BUTTON_SELECTOR,
        """els => els.map(e => {
            const text = window.__auditpilot__.visibleText(e);
            const value = (e.value || '').trim();
            const ariaLabel = (e.getAttribute('aria-label') || '').trim();
            const accessible = window.__auditpilot__.accessibleName(e);
            return {
                text: text || value || ariaLabel || '',
                accessible_name: accessible.name,
                name_source: accessible.source,
                id: e.getAttribute('id') || null,
                class_name: (e.getAttribute('class') || '').trim() || null,
                button_type: (e.getAttribute('type') || e.tagName || '').toLowerCase(),
                selector: window.__auditpilot__.computeSelector(e),
                section: window.__auditpilot__.computeSection(e),
                dom_excerpt: window.__auditpilot__.domExcerpt(e),
                hidden_from_at: window.__auditpilot__.hiddenFromAT(e),
            };
        })""",
    )
    buttons = [
        ButtonData(
            text=b["text"],
            id=b["id"],
            class_name=b["class_name"],
            button_type=b["button_type"],
            selector=b["selector"],
            section=b["section"],
            accessible_name=b.get("accessible_name"),
            name_source=b.get("name_source"),
            dom_excerpt=b.get("dom_excerpt"),
            hidden_from_at=b.get("hidden_from_at"),
        )
        for b in raw_buttons
    ]

    raw_links = await page.eval_on_selector_all(
        "a[href]",
        "els => els.map(e => ({text: (e.innerText || '').trim(), href: e.getAttribute('href') || ''}))",
    )
    links = [
        LinkData(text=link["text"] or None, href=link["href"])
        for link in raw_links
        if link["href"]
    ]

    raw_inputs = await page.eval_on_selector_all(
        _INPUT_SELECTOR,
        """els => els.map(e => {
            const id = e.getAttribute('id');
            const type = (e.getAttribute('type') || e.tagName || '').toLowerCase();
            let hasLabel = false;
            if (id) {
                try {
                    const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
                    if (lbl) hasLabel = true;
                } catch (err) { /* invalid selector, ignore */ }
            }
            if (!hasLabel && e.closest('label')) hasLabel = true;
            const ariaLabel = (e.getAttribute('aria-label') || '').trim();
            if (!hasLabel && ariaLabel) hasLabel = true;
            const ariaLabelledby = (e.getAttribute('aria-labelledby') || '').trim();
            if (!hasLabel && ariaLabelledby) hasLabel = true;
            return {
                type,
                id,
                name: e.getAttribute('name'),
                has_label: hasLabel,
                placeholder: (e.getAttribute('placeholder') || '').trim() || null,
                title: (e.getAttribute('title') || '').trim() || null,
                selector: window.__auditpilot__.computeSelector(e),
                section: window.__auditpilot__.computeSection(e),
                dom_excerpt: window.__auditpilot__.domExcerpt(e),
                hidden_from_at: window.__auditpilot__.hiddenFromAT(e),
            };
        })""",
    )
    inputs = [
        InputData(
            type=inp["type"],
            id=inp["id"],
            name=inp["name"],
            has_label=inp["has_label"],
            placeholder=inp.get("placeholder"),
            title=inp.get("title"),
            selector=inp.get("selector"),
            section=inp.get("section"),
            dom_excerpt=inp.get("dom_excerpt"),
            hidden_from_at=inp.get("hidden_from_at"),
        )
        for inp in raw_inputs
    ]

    raw_og_tags = await page.eval_on_selector_all(
        "meta[property]",
        """els => els
            .filter(e => (e.getAttribute('property') || '').toLowerCase().startsWith('og:'))
            .map(e => ({
                property: (e.getAttribute('property') || '').toLowerCase(),
                content: e.getAttribute('content') || '',
            }))""",
    )
    open_graph = {tag["property"]: tag["content"] for tag in raw_og_tags if tag["property"]}

    # The copy a visitor can read, for the Copy agent. innerText skips
    # display:none content, so closed menus and inactive slides stay out.
    body_text = await page.evaluate(
        """() => {
            const root = document.querySelector('main') || document.body;
            return root ? root.innerText.replace(/\\s+/g, ' ').trim().slice(0, 8000) : '';
        }"""
    )

    return ScrapedPageData(
        url=url,
        final_url=final_url,
        http_status=http_status,
        title=title or None,
        meta_description=meta_description or None,
        h1_tags=h1_tags,
        hidden_h1_tags=hidden_h1_tags,
        h2_tags=h2_tags,
        images=images,
        buttons=buttons,
        links=links,
        inputs=inputs,
        open_graph=open_graph,
        body_text=body_text or None,
    )
