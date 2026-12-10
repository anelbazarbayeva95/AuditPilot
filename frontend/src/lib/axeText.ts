/**
 * Plain-language text for axe-core rules, keyed by `Recommendation.rule_id`.
 *
 * The backend gives each axe finding its own description (axe's requirement
 * and the reasons it failed this element, or the measured contrast ratio) and
 * a link to the rule's documentation. What it doesn't give is the reader-
 * facing "why it matters" and a short fix, so those live here for the rules a
 * typical page fails. A rule not listed gets no invented text: callers show
 * the backend's description and the rule reference instead.
 *
 * Keyed by rule id, not title: ids are the contract, titles are copy.
 */

interface AxeRuleText {
  why: string
  fix: string
}

const NAME_FOR_CONTROL: AxeRuleText = {
  why: "A screen reader announces only the control's role, such as \"button\", so its purpose is hidden from people who can't see it.",
  fix: "Give it visible text, or an aria-label when it shows only an icon.",
}

const AXE_RULE_TEXT: Record<string, AxeRuleText> = {
  "image-alt": {
    why: "Screen readers can't describe the image to people who can't see it, and search engines can't index it.",
    fix: 'Add an alt attribute describing the image\'s purpose, or alt="" if it is purely decorative.',
  },
  "input-image-alt": {
    why: "An image button with no text alternative is announced without saying what it does.",
    fix: "Add an alt attribute that names the button's action.",
  },
  "role-img-alt": {
    why: "An element presented as an image has no text alternative for screen readers.",
    fix: "Add an aria-label or aria-labelledby describing the image.",
  },
  "svg-img-alt": {
    why: "An SVG presented as an image has no text alternative for screen readers.",
    fix: "Add a <title> inside the SVG, or an aria-label on it.",
  },
  "button-name": NAME_FOR_CONTROL,
  "input-button-name": NAME_FOR_CONTROL,
  "aria-command-name": NAME_FOR_CONTROL,
  "link-name": {
    why: "A link with no text is announced as just \"link\" or as its URL, so people can't tell where it goes.",
    fix: "Give the link text that says where it goes, or an aria-label when it shows only an icon or image.",
  },
  label: {
    why: "People using assistive technology aren't told what the field is for, which makes forms hard to complete.",
    fix: 'Associate a visible <label for="…"> with the field, or point aria-labelledby at visible text.',
  },
  "select-name": {
    why: "A dropdown with no label is announced without saying what it chooses.",
    fix: 'Associate a visible <label for="…"> with the <select>.',
  },
  "color-contrast": {
    why: "Low-contrast text is hard to read for people with low vision, and for everyone on a phone in sunlight.",
    fix: "Darken the text or lighten its background until it reaches the ratio shown: 4.5:1 for body text, 3:1 for large text.",
  },
  "document-title": {
    why: "The title names the page in browser tabs, search results, shared links and screen readers.",
    fix: "Add a unique, descriptive <title> to the page's <head>.",
  },
  "html-has-lang": {
    why: "Without a declared language, screen readers may read the page with the wrong voice and pronunciation.",
    fix: 'Add a lang attribute to <html>, for example lang="en".',
  },
  "html-lang-valid": {
    why: "An invalid language code means screen readers can't pick the right voice for the page.",
    fix: 'Use a valid language code on <html>, for example lang="en".',
  },
  "frame-title": {
    why: "Screen reader users aren't told what an untitled frame contains before entering it.",
    fix: "Add a title attribute to the <iframe> describing its content.",
  },
  "aria-allowed-attr": {
    why: "An ARIA attribute the element's role doesn't support can be ignored or misread by assistive technology.",
    fix: "Remove the attribute, or change the element's role to one that supports it.",
  },
  "aria-required-attr": {
    why: "A role missing a required attribute (for example a checkbox without aria-checked) can't report its state.",
    fix: "Add the attribute the role requires, with the element's current value.",
  },
  "aria-valid-attr-value": {
    why: "An ARIA attribute with an invalid value can make assistive technology report the wrong state or relationship.",
    fix: "Correct the value; for references, point at an id that exists on the page.",
  },
  "aria-hidden-focus": {
    why: "Keyboard users can tab to an element that screen readers are told doesn't exist, which leaves them on a silent control.",
    fix: 'Remove aria-hidden, or make the focusable elements inside it unfocusable (tabindex="-1" or disabled).',
  },
  "target-size": {
    why: "Small, crowded tap targets are hard to hit for people with limited dexterity, and on touch screens generally.",
    fix: "Make the control at least 24×24 CSS pixels, or leave enough space around it.",
  },
  "meta-viewport": {
    why: "Disabling zoom stops people with low vision from enlarging the page on mobile.",
    fix: "Remove user-scalable=no and any maximum-scale below 2 from the viewport meta tag.",
  },
  list: {
    why: "A list with unexpected children isn't announced as a list, so screen reader users lose the item count and structure.",
    fix: "Put only <li> elements (or script/template) directly inside <ul> and <ol>.",
  },
  listitem: {
    why: "A list item outside a list isn't announced as part of one.",
    fix: "Wrap the <li> elements in a <ul> or <ol>.",
  },
  "aria-required-parent": {
    why: "A role like treeitem or menuitem is only meaningful inside its container role; on its own, a screen reader can't say where the item belongs or how many there are.",
    fix: "Place it inside the role it requires, or remove the role and let the native element speak for itself.",
  },
  "aria-required-children": {
    why: "A container role like tree or menu promises a set of items; when its children aren't those items, screen readers announce an empty or broken widget.",
    fix: "Give it the child roles it requires, or remove the role. Plain navigation lists rarely need tree or menubar.",
  },
  "definition-list": {
    why: "A definition list with unexpected children loses the term-and-definition pairing screen readers announce.",
    fix: "Put only <dt> and <dd> groups (or script/template) directly inside <dl>.",
  },
  dlitem: {
    why: "A term or definition outside a <dl> isn't announced as part of one.",
    fix: "Wrap the <dt> and <dd> elements in a <dl>.",
  },
}

export function axeWhyItMatters(ruleId: string | null | undefined): string | null {
  return (ruleId && AXE_RULE_TEXT[ruleId]?.why) || null
}

export function axeFix(ruleId: string | null | undefined): string | null {
  return (ruleId && AXE_RULE_TEXT[ruleId]?.fix) || null
}
