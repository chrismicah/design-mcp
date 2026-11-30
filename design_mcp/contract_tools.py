"""Contract-first calls shared by the server and verification fixtures."""

from __future__ import annotations

import base64
import binascii
from collections import Counter
from difflib import unified_diff
import hashlib
from io import BytesIO
import os
from typing import Annotated, Literal
from urllib.parse import urlsplit

from anyio import to_thread
from pydantic import Field, StringConstraints

from .contract import (
    DEFAULT_MOTION, DesignContract, Digest, Platform, Prose, Short, Source, StrictModel, Surface, TOKEN_GROUPS,
    digest, markdown, parse, starter_tokens, token_css,
)
from .contract_audit import audit_source, extract_source, polish_source
from .contract_store import ContractRequest, ReadContract, Workspace
from .direction_records import library
from .directions import direct
from .resources import read_json
from .review.address import credentials_reason, local_address_reason
from .review.evidence import inspect_url

SourceFormat = Literal["html", "css", "jsx"]
WebURL = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2048)]
PNG = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=8 * 1024 * 1024)]
Limit = Annotated[int, Field(strict=True, ge=1, le=10)]
MAX_PNG_PIXELS = 4096 * 4096


class Screenshot(StrictModel):
    png_base64: PNG
    label: Short = "supplied screenshot"


class Interaction(StrictModel):
    purpose: Literal["confirm", "orient", "enter", "exit", "decorate", "none"]
    trigger: Short
    component: Short
    platform: Platform = "web"
    frequent: bool = False
    interruptible: bool = True
    needs_sequence: bool = False
    existing_motion_runtime: bool = False


class IndependentReview(StrictModel):
    reviewer: Short
    source_sha256: Digest
    contract_sha256: Digest
    mode: Literal["fresh-context", "separate-reviewer"]
    evidence: Prose
    interaction_observed: Prose
    mobile_observed: Prose
    keyboard_observed: Prose
    reduced_motion_observed: Prose
    high_contrast_observed: Prose
    outcome: Literal["pass", "revise"]
    remaining_issues: list[Short] = Field(default_factory=list, max_length=10)


def _public_url(url: str) -> str:
    clean, removed = inspect_url(url)
    if removed:
        raise ValueError(credentials_reason(removed))
    if urlsplit(clean).scheme not in {"http", "https"} or local_address_reason(clean):
        raise ValueError(local_address_reason(clean) or "Use a public HTTP or HTTPS URL.")
    return clean


def _pixels(screenshot: Screenshot) -> dict:
    from PIL import Image, UnidentifiedImageError

    try:
        data = base64.b64decode(screenshot.png_base64, validate=True)
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            width, height = image.size
            if width * height > MAX_PNG_PIXELS:
                raise ValueError("Use a screenshot of at most 16 million pixels.")
            image.thumbnail((160, 160))
            rgba = image.convert("RGBA")
            quantized = rgba.convert("RGB").quantize(colors=12)
            palette = quantized.getpalette()
            counts = Counter(index for index, alpha in zip(quantized.tobytes(), rgba.getchannel("A").tobytes()) if alpha >= 250)
            colors = [{"value": "#" + bytes(palette[index * 3:index * 3 + 3]).hex(), "samples": count}
                      for index, count in counts.most_common(6)]
    except (binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError("Supply a complete PNG as base64 without a data-URL prefix.") from error
    return {"label": screenshot.label, "sha256": hashlib.sha256(data).hexdigest(), "width": width, "height": height,
            "palette_sample": colors, "coverage": "Opaque sampled pixels only. Palette samples do not identify semantic roles."}


async def generate_design_system(
    product_description: Prose,
    audience: Prose | None = None,
    primary_task: Prose | None = None,
    surface: Surface | None = None,
    platform: Platform = "web",
    reference_urls: Annotated[list[WebURL], Field(max_length=4)] | None = None,
    screenshots: Annotated[list[Screenshot], Field(max_length=2)] | None = None,
) -> dict:
    """Draft a sourced design contract and platform token values. Use load_or_update_design_md to persist it. Do not call for routine edits to an established contract."""
    evidence = {"links_for_comparison": [_public_url(url) for url in (reference_urls or [])],
                "screenshots": [await to_thread.run_sync(_pixels, item) for item in (screenshots or [])]}
    brief = " ".join(item for item in (product_description, audience, primary_task) if item)
    mapped = {"settings": "form", "empty-state": "dashboard"}.get(surface, surface)
    result = await direct(brief[:12000], surface=mapped)
    if "direction" not in result:
        raise ValueError(result["error"])
    direction = result["direction"]
    task = primary_task or direction["action"]["instruction"]
    sample = evidence["screenshots"]
    rationale = [direction["summary"], "Keep one focal decision and put the primary action beside the information it depends on."]
    if sample:
        rationale.append("Compare the sampled tones to the proposed canvas and accent on the live target before adapting the reference.")
    if evidence["links_for_comparison"]:
        rationale.append("Open the supplied links in the design workflow and record element-level evidence before transferring their choices.")
    contract = DesignContract(
        product=product_description.splitlines()[0][:160],
        audience=audience or "People who need to complete the primary task in this brief.",
        primary_task=task,
        premise=direction["layout"]["focus"],
        composition=" ".join([direction["layout"]["skeleton"], direction["layout"]["desktop"], direction["layout"]["mobile"]]),
        platforms=[platform],
        tokens=starter_tokens(direction, result["interaction"]),
    )
    return {"contract": contract.model_dump(), "markdown": markdown(contract), "tokens_css": token_css(contract),
            "rationale": rationale, "direction_id": direction["id"], "sources": direction["sources"],
            "reference_evidence": evidence, "assumptions": result["assumptions"],
            "questions": result["questions"][:1], "checklist": _checklist()}


def load_or_update_design_md(request: ContractRequest) -> dict:
    """Read a contract, preview one change, or confirm its exact diff. Use explicit workspace settings and review the diff before confirming. No arbitrary paths or source-file edits."""
    workspace = Workspace()
    if isinstance(request, ReadContract):
        result = workspace.read(request.file)
        if result["exists"]:
            try:
                result["contract"] = parse(result["markdown"]).model_dump()
            except ValueError:
                result["contract"] = None
                result["guidance"] = "The existing Markdown has no valid contract. Preview adoption or repair its contract block."
        return result
    return workspace.change(request)


def _checklist() -> list[str]:
    return [
        "Use one focal idea tied to the primary task. Remove repeated card grids, nested cards and decorative icon tiles.",
        "Use the documented typography and palette. Review default font stacks, indigo gradients and low-contrast text.",
        "Use token references for color, typography, spacing, radius, elevation and motion.",
        "Exercise the primary action, focus, recovery and visible feedback on desktop and at 390 CSS px.",
        "Check native reading order or keyboard order, enlarged text, high contrast and reduced motion.",
        "Record independent live review against the exact candidate and contract hashes.",
    ]


def _capture(url: str, *, tokens: bool = False) -> tuple[dict, dict]:
    from .review.evidence import normalize
    from .review.isolated import capture_pasted_url

    if os.environ.get("DESIGN_MCP_ALLOW_URL_CAPTURE") != "1":
        raise ValueError("URL capture is disabled. Set DESIGN_MCP_ALLOW_URL_CAPTURE=1 or supply source or a PNG.")
    raw = capture_pasted_url(_public_url(url), include_style_samples=tokens)
    return normalize(raw), raw.get("style_samples", {})


def configured_contract() -> DesignContract | None:
    if not os.environ.get("DESIGN_MCP_WORKSPACE"):
        return None
    workspace = Workspace()
    for file in ("DESIGN.md", ".design"):
        document = workspace.read(file)
        if document["exists"]:
            return parse(document["markdown"])
    return None


async def audit_for_slop(
    source_code: Source | None = None,
    source_format: SourceFormat = "html",
    url: WebURL | None = None,
    screenshot: Screenshot | None = None,
    contract: DesignContract | None = None,
) -> dict:
    """Find concrete source or rendered defects. Submit source for token compliance, a public URL for measured geometry, or a PNG for pixel evidence. Do not use this as aesthetic approval."""
    if not any((source_code, url, screenshot)):
        raise ValueError("Supply source_code, url, screenshot, or a combination.")
    if contract is None:
        contract = await to_thread.run_sync(configured_contract)
    findings, gaps, coverage = [], [], {}
    if contract:
        coverage["contract_sha256"] = digest(markdown(contract))
    if source_code:
        source_findings, _, gaps = audit_source(source_code, source_format, contract)
        findings.extend(source_findings)
        coverage["source"] = {"format": source_format, "sha256": digest(source_code)}
    if url:
        from .review.checks import local_findings

        evidence, _ = await to_thread.run_sync(_capture, url)
        for row in local_findings(evidence):
            findings.append({"rule": row["check"], "severity": "high", "line": None, "evidence": "rendered",
                             "location": row["evidence"].get("locator"), "detail": row["problem"],
                             "fix": row["change"], "exception": None})
        coverage["rendered"] = {"url": evidence["capture"]["url"], "viewport": evidence["frames"][0]["viewport"],
                                "screenshot_sha256": evidence["frames"][0]["screenshot"]["sha256"],
                                "checks": ["sampled flat-background contrast", "horizontal overflow", "covered controls"]}
        gaps.append("The URL capture covers one passive viewport. Exercise keyboard, interaction, mobile and visual craft separately.")
    if screenshot:
        coverage["screenshot"] = await to_thread.run_sync(_pixels, screenshot)
        gaps.append("Screenshot pixels alone do not establish text contrast, font identity, reflow, or working controls.")
    if not source_code:
        gaps.append("Supply source to check token references, overrides and source-level defaults.")
    findings.sort(key=lambda row: ({"high": 0, "medium": 1, "exception": 2}[row["severity"]], row["line"] or 0))
    return {"findings": findings[:100], "finding_count": len(findings), "coverage": coverage, "gaps": gaps,
            "checklist": _checklist(),
            "status": "findings" if any(row["severity"] != "exception" for row in findings) else "needs-live-review"}


def apply_animation_rules(interaction: Interaction, contract: DesignContract | None = None) -> dict:
    """Choose the smallest purposeful motion, with tokenized implementation and reduced-motion behavior. Use instantaneous state changes for decorative or routine feedback. Do not apply code automatically."""
    contract = contract or configured_contract()
    tokens = contract.tokens if contract else DEFAULT_MOTION
    purpose, platform = interaction.purpose, interaction.platform
    duration = "motion-" + {"enter": "enter", "exit": "exit"}.get(purpose, "feedback")
    properties: list[str] = []
    tool = "instant"
    if purpose not in {"none", "decorate"} and not (interaction.frequent and purpose == "confirm"):
        properties = ["opacity"] if purpose in {"confirm", "exit"} else ["transform", "opacity"]
        if platform == "swiftui":
            tool = "SwiftUI value animation"
        elif interaction.needs_sequence:
            tool = "Motion" if interaction.existing_motion_runtime else "WAAPI"
        elif purpose in {"enter", "exit"}:
            tool = "@starting-style" if purpose == "enter" else "CSS transition with mounted exit"
        else:
            tool = "CSS transition"
    else:
        duration = "motion-instant"
    return {
        "component": interaction.component, "trigger": interaction.trigger, "purpose": purpose,
        "choice": tool, "properties": properties, "duration_token": duration,
        "easing_token": "motion-easing" if properties else None,
        "duration_ms": int(tokens[duration][:-2]), "easing": tokens["motion-easing"] if properties else None,
        "timing_source": "contract" if contract else "starter-roles",
        "reduced_motion": "Show the final state immediately. Keep the same focus, status and permissible actions.",
        "interruption": ("Reverse or retarget from the current presentation state. Only the latest interaction may complete."
                         if interaction.interruptible else
                         "On retrigger or navigation, cancel pending animation and show the latest settled state."),
        "exit": "Restore focus before removing an exiting interactive region. Do not wait for motion to update semantics.",
        "implementation": _motion_code(tool, properties, duration),
    }


def _motion_code(tool: str, properties: list[str], duration: str) -> str:
    if tool == "instant":
        return "Commit the semantic state and visible result in the same input update."
    if tool == "SwiftUI value animation":
        return r"""// Map DesignTokens to the DESIGN.md roles before use.
@Environment(\.accessibilityReduceMotion) private var reduceMotion
// Attach to the value whose opacity or transform changes.
.animation(reduceMotion ? nil : DesignTokens.motionFeedback, value: isPresented)""".replace(
            "motionFeedback", {"motion-enter": "motionEnter", "motion-exit": "motionExit"}.get(duration, "motionFeedback"))
    if tool in {"WAAPI", "Motion"}:
        call = "animate(element, keyframes, {duration: durationMs / 1000, ease: easing})" if tool == "Motion" else (
            "element.animate(keyframes, {duration: durationMs, easing, fill: 'none'})")
        cancel = "active?.stop()" if tool == "Motion" else "active?.cancel()"
        return f"""// Persist active per component. Pass keyframes for {', '.join(properties)} only.
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const durationMs = Number.parseFloat(getComputedStyle(element).getPropertyValue('--{duration}'));
const easing = getComputedStyle(element).getPropertyValue('--motion-easing').trim();
{cancel};
active = reduced ? undefined : {call};
// Capture current presentation before canceling. Commit the semantic end state immediately."""
    transition = ", ".join(f"{prop} var(--{duration}) var(--motion-easing)" for prop in properties)
    extra = ""
    if tool == "@starting-style":
        extra = "\n@starting-style { .design-feedback { opacity: var(--motion-hidden-opacity); transform: translateY(var(--motion-distance)); } }"
    elif tool.endswith("mounted exit"):
        extra = "\n.design-feedback[data-exiting] { opacity: var(--motion-hidden-opacity); }"
    else:
        extra = "\n.design-feedback[data-pending] { opacity: var(--motion-hidden-opacity);"
        if "transform" in properties:
            extra += " transform: translateY(var(--motion-distance));"
        extra += " }"
    return (f".design-feedback {{ opacity: var(--motion-rest-opacity); transition: {transition}; }}{extra}\n"
            "@media (prefers-reduced-motion: reduce) { .design-feedback { transition: none; } }")


def reference_catalog() -> list[dict]:
    directions = []
    for record in library().values():
        directions.append({"id": record.id, "kind": "direction", "title": record.title, "summary": record.summary,
                           "surface": record.surface, "sources": [source.model_dump() for source in record.sources], "tags": record.tags})
    return directions + read_json("contract-components.json")


def search_design_references(
    query: Short, kind: Literal["direction", "component", "contract", "any"] = "any", limit: Limit = 5,
) -> dict:
    """Search installed directions, reviewed component pointers or the explicitly configured workspace contract. Do not use this call to install dependencies or search the live web."""
    import re

    words = set(re.findall(r"[\w-]+", query.casefold()))
    catalog = reference_catalog() if kind != "contract" else []
    if kind == "contract" and os.environ.get("DESIGN_MCP_WORKSPACE"):
        workspace = Workspace()
        for filename in ("DESIGN.md", ".design"):
            record = workspace.read(filename)
            if not record["exists"]:
                continue
            try:
                contract = parse(record["markdown"])
            except ValueError:
                continue
            catalog.append({"id": filename, "kind": "contract", "title": contract.product,
                            "summary": contract.premise, "tags": [contract.audience, contract.primary_task],
                            "resource": f"design://workspace/{filename}", "sha256": record["sha256"]})
    ranked = []
    for row in catalog:
        if kind != "any" and row["kind"] != kind:
            continue
        searchable = " ".join([row["title"], row["summary"], *row["tags"]]).casefold()
        score = len(words & set(re.findall(r"[\w-]+", searchable)))
        if score:
            ranked.append((score, row))
    ranked.sort(key=lambda item: (-item[0], item[1]["id"]))
    return {"results": [row for _, row in ranked[:limit]], "count": len(ranked),
            "scope": ("Configured project design files." if kind == "contract" else
                      "Bundled sources and component pointers. Confirm current upstream behavior before adoption.")}


async def extract_tokens_from_url_or_code(
    source_code: Source | None = None, source_format: SourceFormat = "css", url: WebURL | None = None,
) -> dict:
    """Extract observed design values from CSS or a public rendered URL. Use source for authored values. Do not infer a site's design system or adopt observed values without review."""
    if (source_code is None) == (url is None):
        raise ValueError("Choose exactly one of source_code or url.")
    if source_code is not None:
        return extract_source(source_code, source_format) | {
            "coverage": "Authored declarations in the supplied source. Unresolved imports and dynamic styles need compiled CSS.",
            "source_sha256": digest(source_code),
        }
    from functools import partial
    evidence, samples = await to_thread.run_sync(partial(_capture, url, tokens=True))
    return {"observations": {group: samples.get(group, []) for group in TOKEN_GROUPS},
            "coverage": "Computed values from a bounded visible sample at one viewport. Responsive and interactive states are separate.",
            "url": evidence["capture"]["url"], "viewport": evidence["frames"][0]["viewport"]}


def critique_and_polish(
    source_code: Source, contract: DesignContract | None = None, source_format: SourceFormat = "html",
    independent_review: IndependentReview | None = None,
) -> dict:
    """Audit, apply unambiguous stable-token substitutions, and re-audit. Read the returned diff and use a fresh live reviewer for judgment. Do not use this tool to rewrite behavior, render untrusted code, or approve its own candidate."""
    if contract is None:
        contract = configured_contract()
    if contract is None:
        raise ValueError("Supply a design contract or configure a workspace containing one.")
    before, edits, _ = audit_source(source_code, source_format, contract)
    candidate = polish_source(source_code, edits)
    after, _, gaps = audit_source(candidate, source_format, contract)
    sha = digest(candidate)
    contract_sha = digest(markdown(contract))
    blocked = any(row["severity"] != "exception" for row in after)
    review_matches = bool(independent_review and independent_review.source_sha256 == sha
                          and independent_review.contract_sha256 == contract_sha)
    status = "source-findings" if blocked else "awaiting-independent-review"
    if not blocked and review_matches:
        status = ("review-attested" if independent_review.outcome == "pass" and not independent_review.remaining_issues
                  else "review-requests-changes")
    return {"status": status, "source_sha256": sha, "contract_sha256": contract_sha, "polished_source": candidate,
            "required_token_css": token_css(contract),
            "diff": "".join(unified_diff(source_code.splitlines(keepends=True), candidate.splitlines(keepends=True),
                                          fromfile="original", tofile="candidate")),
            "audit_trail": [{"stage": "source-audit", "finding_count": len(before)},
                            {"stage": "exact-token-substitution", "changed": candidate != source_code},
                            {"stage": "candidate-audit", "finding_count": len(after)},
                            {"stage": "independent-review", "hash_match": review_matches}],
            "findings": after[:100], "finding_count": len(after), "gaps": gaps, "checklist": _checklist(),
            "review": independent_review.model_dump() if review_matches else None,
            "review_instructions": ("Load the returned token CSS if the project does not already provide the tokens. Open the exact candidate in a fresh context. Exercise the main action and failure recovery "
                                    "at desktop and mobile widths. Verify keyboard, contrast, and reduced motion. "
                                    "Return the hashes, observed interaction, conditions, and pass or revise decision.")}
