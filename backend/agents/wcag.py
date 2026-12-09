"""WCAG success criteria by number, for citing axe-core rules.

axe-core tags each rule with the criteria it tests (`wcag143` is 1.4.3) and
with the version/level it belongs to (`wcag2aa`), but not with the
criterion's name. The report cites "WCAG 1.4.3 — Contrast (Minimum) (Level
AA)" for every accessibility finding, so the names live here: every Level A
and AA criterion in WCAG 2.0, 2.1 and 2.2, which is the set the audit runs.
"""

from __future__ import annotations

import re
from typing import Optional

# number -> (name, level)
CRITERIA: dict[str, tuple[str, str]] = {
    "1.1.1": ("Non-text Content", "A"),
    "1.2.1": ("Audio-only and Video-only (Prerecorded)", "A"),
    "1.2.2": ("Captions (Prerecorded)", "A"),
    "1.2.3": ("Audio Description or Media Alternative (Prerecorded)", "A"),
    "1.2.4": ("Captions (Live)", "AA"),
    "1.2.5": ("Audio Description (Prerecorded)", "AA"),
    "1.3.1": ("Info and Relationships", "A"),
    "1.3.2": ("Meaningful Sequence", "A"),
    "1.3.3": ("Sensory Characteristics", "A"),
    "1.3.4": ("Orientation", "AA"),
    "1.3.5": ("Identify Input Purpose", "AA"),
    "1.4.1": ("Use of Color", "A"),
    "1.4.2": ("Audio Control", "A"),
    "1.4.3": ("Contrast (Minimum)", "AA"),
    "1.4.4": ("Resize Text", "AA"),
    "1.4.5": ("Images of Text", "AA"),
    "1.4.10": ("Reflow", "AA"),
    "1.4.11": ("Non-text Contrast", "AA"),
    "1.4.12": ("Text Spacing", "AA"),
    "1.4.13": ("Content on Hover or Focus", "AA"),
    "2.1.1": ("Keyboard", "A"),
    "2.1.2": ("No Keyboard Trap", "A"),
    "2.1.4": ("Character Key Shortcuts", "A"),
    "2.2.1": ("Timing Adjustable", "A"),
    "2.2.2": ("Pause, Stop, Hide", "A"),
    "2.3.1": ("Three Flashes or Below Threshold", "A"),
    "2.4.1": ("Bypass Blocks", "A"),
    "2.4.2": ("Page Titled", "A"),
    "2.4.3": ("Focus Order", "A"),
    "2.4.4": ("Link Purpose (In Context)", "A"),
    "2.4.5": ("Multiple Ways", "AA"),
    "2.4.6": ("Headings and Labels", "AA"),
    "2.4.7": ("Focus Visible", "AA"),
    "2.4.11": ("Focus Not Obscured (Minimum)", "AA"),
    "2.5.1": ("Pointer Gestures", "A"),
    "2.5.2": ("Pointer Cancellation", "A"),
    "2.5.3": ("Label in Name", "A"),
    "2.5.4": ("Motion Actuation", "A"),
    "2.5.7": ("Dragging Movements", "AA"),
    "2.5.8": ("Target Size (Minimum)", "AA"),
    "3.1.1": ("Language of Page", "A"),
    "3.1.2": ("Language of Parts", "AA"),
    "3.2.1": ("On Focus", "A"),
    "3.2.2": ("On Input", "A"),
    "3.2.3": ("Consistent Navigation", "AA"),
    "3.2.4": ("Consistent Identification", "AA"),
    "3.2.6": ("Consistent Help", "A"),
    "3.3.1": ("Error Identification", "A"),
    "3.3.2": ("Labels or Instructions", "A"),
    "3.3.3": ("Error Suggestion", "AA"),
    "3.3.4": ("Error Prevention (Legal, Financial, Data)", "AA"),
    "3.3.7": ("Redundant Entry", "A"),
    "3.3.8": ("Accessible Authentication (Minimum)", "AA"),
    # Removed in WCAG 2.2; axe still tags a few rules with it.
    "4.1.1": ("Parsing", "A"),
    "4.1.2": ("Name, Role, Value", "A"),
    "4.1.3": ("Status Messages", "AA"),
}

# "wcag1410" -> 1.4.10. Principle and guideline are single digits in every
# WCAG version; the rest is the criterion. Level tags ("wcag21aa") have letters
# and don't match.
_TAG = re.compile(r"^wcag(\d)(\d)(\d{1,2})$")


def criteria_from_tags(tags: list[str]) -> list[str]:
    """Criterion numbers named by axe-core tags, in tag order, without repeats."""
    numbers: list[str] = []
    for tag in tags:
        match = _TAG.match(tag)
        if match:
            number = ".".join(match.groups())
            if number not in numbers:
                numbers.append(number)
    return numbers


def cite(number: str) -> str:
    """'WCAG 1.4.3 — Contrast (Minimum) (Level AA)'; just the number if it's unknown."""
    if number in CRITERIA:
        name, level = CRITERIA[number]
        return f"WCAG {number} — {name} (Level {level})"
    return f"WCAG {number}"


def cite_tags(tags: list[str]) -> Optional[str]:
    """The citation for an axe rule's tags. Several criteria are joined with '; '."""
    numbers = criteria_from_tags(tags)
    if not numbers:
        return None
    return "; ".join(cite(number) for number in numbers)
