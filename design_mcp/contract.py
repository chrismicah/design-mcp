"""Versioned contract payload embedded in a human-readable DESIGN.md."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_DOCUMENT = 128 * 1024
MAX_SOURCE = 160 * 1024
TOKEN_GROUPS = ("color", "type", "space", "radius", "elevation", "motion")
DEFAULT_MOTION = {
    "motion-instant": "0ms", "motion-feedback": "140ms", "motion-enter": "180ms",
    "motion-exit": "120ms", "motion-easing": "cubic-bezier(.2,.7,.2,1)",
    "motion-distance": ".25rem", "motion-rest-opacity": "1", "motion-hidden-opacity": "0",
}
TOKENS = {
    "color": {"canvas", "ink", "accent", "on-accent", "focus", "contrast-canvas", "contrast-ink"},
    "type": {"display", "body", "title-size", "body-size", "display-weight", "body-leading", "tracking"},
    "space": {"small", "medium", "large", "section", "target"},
    "radius": {"control"},
    "elevation": {"overlay", "focus-ring"},
    "motion": {"instant", "feedback", "enter", "exit", "easing", "distance", "rest-opacity", "hidden-opacity"},
}
# Restrict token values to portable CSS values. A contract isn't a vehicle for scripts or remote imports.
_CSS_VALUE = re.compile(r"""[\w .,#%+*/()'"-]+""", re.ASCII)
_FENCE = re.compile(r"(?m)^\x60{3}design-contract[ \t]*\r?\n([\s\S]*?)^\x60{3}[ \t]*(?=\r?$)")

Short = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=160)]
Prose = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=4000)]
Source = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=MAX_SOURCE)]
TokenName = Annotated[str, StringConstraints(strict=True, pattern=r"^(color|type|space|radius|elevation|motion)-[a-z][a-z0-9-]{0,47}$")]
TokenValue = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=160)]
Surface = Literal["landing", "dashboard", "form", "mobile", "editorial", "settings", "empty-state"]
Platform = Literal["web", "swiftui", "electron"]
Digest = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{64}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DesignContract(StrictModel):
    version: Literal[1] = 1
    product: Short
    audience: Prose
    primary_task: Prose
    premise: Prose
    composition: Prose
    platforms: list[Platform] = Field(min_length=1, max_length=3)
    tokens: dict[TokenName, TokenValue] = Field(max_length=100)
    exceptions: dict[Short, Prose] = Field(default_factory=dict, max_length=15)

    @model_validator(mode="after")
    def validate_tokens(self):
        missing = {f"{group}-{role}" for group, roles in TOKENS.items() for role in roles} - self.tokens.keys()
        if missing:
            raise ValueError("Missing required tokens: " + ", ".join(sorted(missing)))
        for name, value in self.tokens.items():
            if (not _CSS_VALUE.fullmatch(value) or "/*" in value
                    or re.search(r"(?:url|image-set|var)\s*\(", value, re.I)):
                raise ValueError(f"Invalid CSS token value for {name}. Use a standalone native value.")
        if self.tokens["motion-instant"] != "0ms":
            raise ValueError("motion-instant must be 0ms.")
        for name in ("motion-feedback", "motion-enter", "motion-exit"):
            if not re.fullmatch(r"[0-9]{1,4}ms", self.tokens[name]):
                raise ValueError(f"{name} must be a duration in whole milliseconds.")
        return self


class ContractUpdate(StrictModel):
    product: Short | None = None
    audience: Prose | None = None
    primary_task: Prose | None = None
    premise: Prose | None = None
    composition: Prose | None = None
    platforms: list[Platform] | None = Field(default=None, min_length=1, max_length=3)
    tokens: dict[TokenName, TokenValue | None] | None = Field(default=None, max_length=100)
    exceptions: dict[Short, Prose | None] | None = Field(default=None, max_length=15)

    def apply(self, contract: DesignContract) -> DesignContract:
        result = contract.model_dump()
        changes = self.model_dump(exclude_none=True)
        for field in ("tokens", "exceptions"):
            for key, value in changes.pop(field, {}).items():
                if value is None:
                    result[field].pop(key, None)
                else:
                    result[field][key] = value
        return DesignContract.model_validate(result | changes)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _block(contract: DesignContract) -> str:
    return "\x60\x60\x60design-contract\n" + json.dumps(
        contract.model_dump(), ensure_ascii=False, indent=2, sort_keys=True,
    ) + "\n\x60\x60\x60"


def markdown(contract: DesignContract) -> str:
    return (
        "# Design contract\n\n"
        "The versioned block below defines the audience, primary task, art direction and token values. "
        "Generate the platform token definitions from this block. Cite a specific design reason for each exception.\n\n"
        + _block(contract) + "\n\n"
        "## Acceptance\n\n"
        "- Run the source audit against this contract. Resolve blocking findings and review each warning.\n"
        "- Exercise the main action and failure recovery with keyboard or native accessibility input.\n"
        "- Check 390 px reflow, enlarged type, contrast and the reduced-motion path.\n"
        "- Give the exact candidate to a separate reviewer for live critique. Record evidence with the candidate hash.\n"
    )


def _match(document: str) -> re.Match[str]:
    matches = list(_FENCE.finditer(document))
    if len(matches) != 1:
        raise ValueError("DESIGN.md must contain one fenced design-contract block. Start from the bundled template.")
    return matches[0]


def parse(document: str) -> DesignContract:
    if len(document.encode("utf-8")) > MAX_DOCUMENT:
        raise ValueError("Design contract exceeds 128 KiB.")
    def unique_pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate design contract key: {key}.")
            result[key] = value
        return result
    return DesignContract.model_validate(json.loads(_match(document).group(1), object_pairs_hook=unique_pairs))


def replace(document: str, contract: DesignContract) -> str:
    span = _match(document)
    block = _block(contract)
    if "\r\n" in span.group(0):
        block = block.replace("\n", "\r\n")
    return document[:span.start()] + block + document[span.end():]



def append_contract(document: str, contract: DesignContract) -> str:
    if re.search(r"(?m)^\x60{3}design-contract\b", document):
        raise ValueError("This file already has a design-contract block. Repair it before adopting.")
    newline = "\r\n" if "\r\n" in document else "\n"
    return document + newline * 2 + _block(contract).replace("\n", newline) + newline


def token_css(contract: DesignContract) -> str:
    tokens = "\n".join(f"  --{name}: {value};" for name, value in sorted(contract.tokens.items()))
    return (
        ":root {\n" + tokens + "\n}\n"
        "@media (prefers-reduced-motion: reduce) {\n"
        "  :root {\n"
        "    --motion-feedback: var(--motion-instant);\n"
        "    --motion-enter: var(--motion-instant);\n"
        "    --motion-exit: var(--motion-instant);\n"
        "  }\n}\n"
        "@media (prefers-contrast: more) {\n"
        "  :root {\n"
        "    --color-canvas: var(--color-contrast-canvas);\n"
        "    --color-ink: var(--color-contrast-ink);\n"
        "  }\n}\n"
    )


def starter_tokens(direction: dict, interaction: dict) -> dict[str, str]:
    palette, typography = direction["palette"], direction["type"]
    return {
        "color-canvas": palette["paper"], "color-ink": palette["ink"],
        "color-accent": palette["accent"], "color-on-accent": interaction["accent_foreground"],
        "color-focus": palette["ink"], "color-contrast-canvas": "#ffffff", "color-contrast-ink": "#000000",
        "type-display": f'"{typography["display"]}"', "type-body": f'"{typography["body"]}"',
        "type-title-size": f'{typography["ratio"]:.2f}rem', "type-body-size": "1rem",
        "type-display-weight": str(typography["weight"]), "type-body-leading": "1.55",
        "type-tracking": f'{typography["tracking"]}em',
        "space-small": ".5rem", "space-medium": "1rem", "space-large": "1.5rem",
        "space-section": "4rem", "space-target": "44px",
        "radius-control": "0rem", "elevation-overlay": "none",
        "elevation-focus-ring": f'0 0 0 2px {palette["paper"]}, 0 0 0 4px {palette["ink"]}',
        **DEFAULT_MOTION,
    }
