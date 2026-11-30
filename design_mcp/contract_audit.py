"""Source findings with explicit coverage. Submitted source is never executed."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
import re

import tinycss2

from .contract import DesignContract, TOKEN_GROUPS
from .design_checks import inspect_design
from .review.checks import contrast_ratio

_GROUPS = {
    "color": ("color", "background", "background-color", "fill", "stroke", "accent-color", "border-color",
              "outline-color", "text-decoration-color", "caret-color"),
    "type": ("font", "font-family", "font-size", "font-weight", "line-height", "letter-spacing"),
    "space": ("margin", "padding", "gap", "row-gap", "column-gap", "inset", "top", "left", "bottom", "right",
              "width", "height", "min-width", "max-width", "min-height", "max-height", "flex-basis", "outline-offset"),
    "radius": ("border-radius",),
    "elevation": ("box-shadow", "text-shadow", "filter"),
    "motion": ("transition", "animation", "transform", "translate", "scale", "rotate", "opacity"),
}
_LENGTH = re.compile(r"^-?(?:\d*\.)?\d+(?:px|rem|em|ch|ex|lh|cm|mm|in|pt|pc|q|cap)$", re.I)
_VAR = re.compile(r"var\(\s*(--[\w-]+)\s*\)", re.I)
_RULE_FIXES = {
    "brand-font": "Choose a brief-specific type family and set it as the display or body token.",
    "purple-blue-gradient": "Use the contract canvas and a single intentional accent. Keep a gradient only with a named exception.",
    "rounded-shadow": "Define the elevation role for the article or control. Remove shadows that do not separate layers.",
    "default-fade-up": "Remove broad entrance motion. Animate only the element that communicates the state change.",
    "symmetric-cards": "Give the primary content its own region and use a list or table for repeated information.",
    "glass-nav": "Use the canvas color and test text contrast against it.",
}
_HIGH = {"token-literal", "token-drift", "token-unknown", "motion-all", "motion-layout", "card-in-card", "unlabeled-control", "token-contrast", "token-alias", "css-parse"}
_INTERACTIVE = {"button", "a", "input", "select", "textarea", "summary"}

_UTILITY_GROUPS = {
    "space": r"^(?:p[trblxyse]?|m[trblxyse]?|space-[xy]|gap(?:-[xy])?|(?:min-|max-)?[wh])-(?:\d|\[)",
    "color": r"^(?:bg|text|border|fill|stroke|ring|outline)-(?:[a-z]+-\d{2,3}|black|white|\[#)",
    "type": r"^(?:font-(?:sans|serif|mono|thin|light|normal|medium|semibold|bold|extrabold|black)|text-(?:xs|sm|base|lg|xl|\d+xl)|(?:leading|tracking)-[\w-]+)$",
    "radius": r"^rounded(?:-(?:sm|md|lg|xl|\d+xl|full|\[.*\]))?$",
    "elevation": r"^shadow(?:-(?:xs|sm|md|lg|xl|\d+xl|inner|\[.*\]))?$",
    "motion": r"^(?:duration|delay|ease|animate|opacity)-(?!none$)[\w\[\]-]+$",
}


def _literal_utility(name):
    # A variant ending at a top-level colon is outside the utility itself.
    utility = re.sub(r"^(?:[^:\[\]]+?:|\[[^\]]+\]:)+", "", name).lstrip("!-")
    if "var(" in utility:
        return None
    return next((group for group, pattern in _UTILITY_GROUPS.items() if re.search(pattern, utility)), None)


@dataclass(frozen=True)
class Declaration:
    name: str
    value: str
    line: int
    column: int
    line_offset: int
    column_offset: int
    inline: bool
    in_keyframes: bool
    conditions: frozenset[str]
    selectors: tuple[str, ...]


class _HTML(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.styles = []
        self.inline = []
        self.tags = []
        self.stack = []
        self.card_depth = 0
        self.cards = []
        self.has_external_css = False
        self.has_stylesheet_script = False
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        line, column = self.getpos()
        self.tags.append((tag, attrs, line))
        if attrs.get("style"):
            self.inline.append((attrs["style"], line - 1, column))
        if tag == "link" and "stylesheet" in (attrs.get("rel") or "").split():
            self.has_external_css = True
        if tag == "script":
            self.has_stylesheet_script = True
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            classes = (attrs.get("class") or attrs.get("classname") or "").casefold().split()
            card = any(name in {"card", "panel-card", "feature-card", "ui-card"} for name in classes)
            if card and self.card_depth:
                self.cards.append(line)
            self.card_depth += int(card)
            self.stack.append((tag, card))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                self.card_depth -= sum(card for _, card in self.stack[index:])
                del self.stack[index:]
                return

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] == "style":
            line, column = self.getpos()
            self.styles.append((data, line - 1, column))


def _declarations(source, line_offset=0, column_offset=0, *, inline=False):
    errors = []

    def walk(items, in_keyframes=False, conditions=frozenset(), selectors=()):
        for item in items:
            if item.type == "error":
                errors.append((line_offset + item.source_line, item.source_column, item.message))
            elif item.type == "declaration":
                yield Declaration(item.name if item.name.startswith("--") else item.lower_name, tinycss2.serialize(item.value).strip(),
                                  line_offset + item.source_line, item.source_column,
                                  line_offset, column_offset, inline, in_keyframes, conditions, selectors)
            elif item.type in {"qualified-rule", "at-rule"} and item.content is not None:
                # @font-face descriptors define the loaded font, while consumer declarations use tokens.
                if item.type == "at-rule" and item.lower_at_keyword in {"font-face", "property", "counter-style"}:
                    continue
                children = tinycss2.parse_blocks_contents(item.content, skip_comments=True, skip_whitespace=True)
                media = conditions
                if item.type == "at-rule" and item.lower_at_keyword == "media":
                    query = tinycss2.serialize(item.prelude).strip().lower()
                    media = media | {re.sub(r"\s+", "", query)}
                scope = selectors
                if item.type == "qualified-rule":
                    scope = selectors + (tinycss2.serialize(item.prelude).strip(),)
                yield from walk(children, in_keyframes or (
                    item.type == "at-rule" and item.lower_at_keyword.endswith("keyframes")
                ), media, scope)
    if inline:
        items = tinycss2.parse_blocks_contents(source, skip_comments=True, skip_whitespace=True)
    else:
        items = tinycss2.parse_stylesheet(source, skip_comments=True, skip_whitespace=True)
    return list(walk(items)), errors


def collect_source(source: str, source_format: str):
    markup = _HTML(source) if source_format in {"html", "jsx"} else None
    blocks = markup.styles if markup else [(source, 0, 0)]
    declarations, errors = [], []
    for content, line, column in blocks + (markup.inline if markup else []):
        inline = markup is not None and (content, line, column) in markup.inline
        parsed, problems = _declarations(content, line, column, inline=inline)
        declarations.extend(parsed)
        errors.extend(problems)
    return declarations, errors, markup


def groups(name: str, value: str) -> set[str]:
    matched = {group for group, properties in _GROUPS.items() if name in properties}
    if re.match(r"^(?:margin|padding|inset)-", name) or name in {"border-width", "outline-width", "stroke-width"}:
        matched.add("space")
    if "radius" in name:
        matched.add("radius")
    if re.match(r"^(?:transition|animation)-", name) and name not in {"transition-property", "animation-name",
            "animation-iteration-count", "animation-fill-mode", "animation-direction", "animation-play-state",
            "animation-composition", "animation-timeline", "animation-range", "animation-range-start", "animation-range-end"}:
        matched.add("motion")
    if re.match(r"^(?:border(?:-[a-z-]+)?|outline)$", name) and not name.endswith(("style", "width", "offset", "radius")):
        if re.search(r"\b(?:px|rem|em)\b|\d(?:px|rem|em)|var\(--space-", value):
            matched.add("space")
        matched.add("color")
    return matched


def _leaves(tokens):
    for token in tokens:
        if token.type.endswith("block"):
            yield from _leaves(token.content)
        elif token.type == "function" and token.lower_name != "var":
            if token.lower_name in {"rgb", "rgba", "hsl", "hsla", "hwb", "lab", "lch", "oklab", "oklch", "color",
                                    "color-mix", "cubic-bezier", "steps", "linear", "drop-shadow"}:
                yield token
            elif token.lower_name not in {"url", "image-set"}:
                yield from _leaves(token.arguments)
        else:
            yield token


def _literals(name, value, relevant):
    tokens = tinycss2.parse_component_value_list(value, skip_comments=True)
    atoms = [token for token in _leaves(tokens) if token.type not in {"whitespace", "literal"}]
    if "type" in relevant and name in {"font", "font-family"}:
        # The complete fallback stack belongs in the type token.
        return [value] if any(token.type != "function" or token.lower_name != "var" for token in atoms) else []
    if "elevation" in relevant and name in {"box-shadow", "text-shadow"}:
        return [value] if any(token.type != "function" or token.lower_name != "var" for token in atoms) and value != "none" else []
    found = []
    for token in atoms:
        raw = token.serialize()
        if token.type == "function" and token.lower_name == "var":
            # A fallback literal is still a hardcoded decision.
            if not _VAR.fullmatch(raw):
                found.append(raw)
            continue
        if raw.lower() in {"none", "normal", "inherit", "initial", "unset", "revert", "revert-layer",
                          "auto", "transparent", "currentcolor", "max-content", "min-content", "fit-content",
                          "solid", "dashed", "dotted", "double", "hidden"}:
            continue
        if raw in {"0", "0px", "0rem", "100%"} and not (relevant & {"type", "motion", "radius"}):
            continue
        if "color" in relevant and (token.type in {"hash", "function"} or _named_color(raw)):
            found.append(raw)
        elif "type" in relevant and token.type in {"number", "string", "dimension", "percentage", "ident"}:
            found.append(raw)
        elif relevant & {"space", "radius"} and (token.type == "dimension" and
                (_LENGTH.fullmatch(raw) or "radius" in relevant) or "radius" in relevant and token.type in {"number", "percentage"}):
            found.append(raw)
        elif "motion" in relevant and (token.type in {"dimension", "number", "percentage", "function"}
                or token.type == "ident" and (raw in {"ease", "ease-in", "ease-out", "ease-in-out", "linear", "step-start", "step-end"})):
            found.append(raw)
        elif "elevation" in relevant and token.type == "function":
            found.append(raw)
    return found


def _named_color(value):
    from tinycss2.color4 import parse_color
    return parse_color(value) is not None


def _finding(rule, line, detail, fix, contract, *, evidence="source", location=None):
    exception = contract.exceptions.get(rule) if contract else None
    return {"rule": rule, "severity": "exception" if exception else ("high" if rule in _HIGH else "medium"),
            "line": line, "location": location, "evidence": evidence, "detail": detail,
            "fix": fix, "exception": exception}


def _components(value):
    groups = [[]]
    for token in tinycss2.parse_component_value_list(value, skip_comments=True):
        if token.type == "literal" and token.value == ",":
            groups.append([])
        elif token.type != "whitespace":
            groups[-1].append(token)
    return groups


def _transition_properties(name, value):
    for group in _components(value):
        if not group:
            continue
        first = group[0]
        if first.type == "ident":
            yield first.lower_value
        elif name == "transition" and first.type == "dimension":
            yield "all"  # An omitted property defaults to all.


def _srgb(value):
    from tinycss2.color4 import parse_color

    color = parse_color(value)
    if getattr(color, "alpha", None) != 1:
        return None
    try:
        rgb = color.to("srgb").coordinates
    except NotImplementedError:
        return None
    return tuple(255 * channel for channel in rgb) if all(channel is not None and 0 <= channel <= 1 for channel in rgb) else None


def _contract_contrast(contract, add):
    for pair in (("color-ink", "color-canvas"), ("color-on-accent", "color-accent"),
                 ("color-contrast-ink", "color-contrast-canvas")):
        foreground, background = (_srgb(contract.tokens[token]) for token in pair)
        location = " / ".join(pair)
        if foreground is None or background is None:
            add("token-contrast-unresolved", 1, "Static contrast is unavailable for this token pair.",
                "Verify the computed contrast over the actual rendered background.", location)
        elif (ratio := contrast_ratio(foreground, background)) < 4.5:
            add("token-contrast", 1, f"The token pair measures {ratio:.2f}:1.",
                "Adjust the foreground or background to reach at least 4.5:1 for ordinary text.", location)


_MOTION_QUERY = "(prefers-reduced-motion:reduce)"
_VARIANT_TOKENS = {"color-ink", "color-canvas", "motion-feedback", "motion-enter", "motion-exit"}


def _reduced_motion_findings(declarations, add):
    zero = {"none", "0s", "0ms", "var(--motion-instant)"}
    motion_names = {"transition", "transition-duration", "animation", "animation-duration"}
    overrides = {(row.selectors, row.name) for row in declarations if _MOTION_QUERY in row.conditions and row.value in zero}
    for row in declarations:
        if row.name not in motion_names or row.value in zero or _MOTION_QUERY in row.conditions:
            continue
        shorthand = row.name.split("-")[0]
        if (row.selectors, shorthand) not in overrides and (row.selectors, shorthand + "-duration") not in overrides:
            add("reduced-motion", row.line, "No matching reduced-motion override was found.",
                "Disable this effect for the same selector under prefers-reduced-motion and verify it in the browser.", row.name)


def _replacement(declaration, contract, relevant, overridden):
    if not contract or declaration.inline or declaration.in_keyframes:
        return None
    value = declaration.value.casefold()
    matches = [key for key, val in contract.tokens.items() if key.split("-")[0] in relevant and val.casefold() == value
               and key not in _VARIANT_TOKENS and key not in overridden]
    return f"var(--{matches[0]})" if len(matches) == 1 else None


def audit_source(source: str, source_format: str, contract: DesignContract | None):
    declarations, errors, markup = collect_source(source, source_format)
    found, edits = [], []

    def add(rule, line, detail, fix, location=None):
        found.append(_finding(rule, line, detail, fix, contract, location=location))

    if contract:
        _contract_contrast(contract, add)
    _reduced_motion_findings(declarations, add)
    overridden = {
        row.name[2:] for row in declarations if row.name.startswith("--") and contract
        and contract.tokens.get(row.name[2:]) != row.value
    }

    for finding in inspect_design(source):
        rule, line = finding["rule"], finding["line"]
        add(rule, line, finding["detail"], _RULE_FIXES.get(rule, "Replace the pattern with the contract's documented composition or control."))
    for line, column, error in errors:
        add("css-parse", line, error, "Fix the CSS syntax or submit the compiled stylesheet.", f"column {column}")
    if markup:
        for line in markup.cards:
            add("card-in-card", line, "One card wraps another card.", "Use a separator or a list inside the outer region.")
        tag_ids = {attrs.get("for") for tag, attrs, _ in markup.tags if tag == "label" and attrs.get("for")}
        # A wrapping label or JSX binding needs the rendered accessibility tree.
        if not any(tag == "label" and not attrs.get("for") for tag, attrs, _ in markup.tags):
            for tag, attrs, line in markup.tags:
                if (tag in {"input", "select", "textarea"} and attrs.get("type") not in {"hidden", "submit", "reset", "button", "image"}
                        and not any(attrs.get(name) for name in ("aria-label", "aria-labelledby", "title"))
                        and attrs.get("id") not in tag_ids):
                    add("unlabeled-control", line, "The source control has no visible label association.",
                        "Add a persistent label with a for/id association and verify its accessible name.")
        for tag, attrs, line in markup.tags:
            if tag in _INTERACTIVE and attrs.get("tabindex") == "-1":
                add("keyboard-exclusion", line, "The control is removed from the tab order.",
                    "Use the native tab order or verify the documented composite-control keyboard pattern.")
            classes = (attrs.get("class") or attrs.get("classname") or "").split()
            if any(re.search(r"(?:^|-)icon-tile$", name) for name in classes):
                add("icon-tile", line, "The section includes an icon tile.", "Keep icons that communicate a functional distinction.")
            for name in classes:
                if group := _literal_utility(name):
                    add("token-literal", line, f"{name} selects a preset or literal {group} value.",
                        f"Map the utility to the project's {group} token or use a token-backed class.", name)
    for row in declarations:
        name, value, line = row.name, row.value, row.line
        if name.startswith("--"):
            key = name[2:]
            if contract and key in contract.tokens:
                alias = {"color-canvas": "color-contrast-canvas", "color-ink": "color-contrast-ink",
                         "motion-feedback": "motion-instant", "motion-enter": "motion-instant",
                         "motion-exit": "motion-instant"}.get(key)
                condition = "(prefers-contrast:more)" if key.startswith("color-") else "(prefers-reduced-motion:reduce)"
                allowed_alias = alias is not None and value == f"var(--{alias})" and condition in row.conditions
                if value != contract.tokens[key] and not allowed_alias:
                    add("token-drift", line, f"{name} differs from the contract.", f"Generate {name}: {contract.tokens[key]};", name)
            continue
        if name in {"transition", "transition-property"}:
            properties = list(_transition_properties(name, value))
            if "all" in properties:
                add("motion-all", line, "Transition includes all properties.", "List transform or opacity explicitly.", name)
            if set(properties) - {"all", "none", "transform", "opacity", "translate", "scale", "rotate"}:
                add("motion-layout", line, "A transition targets a property outside the motion policy.",
                    "Animate transform or opacity, or apply the state instantly.", name)
        if row.in_keyframes and name not in {"transform", "opacity", "translate", "scale", "rotate", "animation-timing-function"}:
            add("motion-layout", line, "A keyframe changes a property outside the motion policy.",
                "Use a transform or opacity keyframe or drop the effect.", name)
        relevant = groups(name, value)
        if not relevant:
            continue
        references = _VAR.findall(value)
        wrong = [item for item in references if (item[2:].split("-")[0] not in relevant
                 or contract is not None and item[2:] not in contract.tokens)]
        if wrong:
            add("token-unknown", line, f"{name} refers to {', '.join(wrong)} outside its contract token group.",
                f"Use a declared {' or '.join(sorted(relevant))} token for {name}.", name)
        if literals := _literals(name, value, relevant):
            replacement = _replacement(row, contract, relevant, overridden)
            add("token-literal", line, f"{name} hardcodes {', '.join(dict.fromkeys(literals))[:180]}.",
                f"Change {name} to {replacement}." if replacement else
                f"Choose or define a {' or '.join(sorted(relevant))} token and reference it in {name}.", name)
            if replacement and not (contract and "token-literal" in contract.exceptions):
                edits.append((row, replacement))
    gaps = ["Rendered contrast, typography, keyboard, responsive behavior and interaction require live evidence.",
            "Source analysis samples supported CSS and markup. It cannot infer generated styles or evaluate application logic."]
    if (markup and markup.has_external_css) or source_format == "jsx":
        gaps.append("Supply compiled CSS for dynamic JSX styles or stylesheets referenced by URL.")
    if contract is None:
        gaps.append("Supply a valid contract to verify token names and values.")
    if errors:
        gaps.append("Some CSS failed to parse.")
    unique = {(row["rule"], row["line"], row["location"]): row for row in found}
    findings = sorted(unique.values(), key=lambda row: ({"high": 0, "medium": 1, "exception": 2}[row["severity"]],
                                                        row["line"], row["rule"]))
    return findings, edits, gaps


def extract_source(source: str, source_format: str) -> dict:
    declarations, errors, _ = collect_source(source, source_format)
    values = {key: Counter() for key in TOKEN_GROUPS}
    for row in declarations:
        if row.name.startswith("--") and row.name[2:].split("-")[0] in values:
            values[row.name[2:].split("-")[0]][row.value] += 1
        for group in groups(row.name, row.value):
            if not _VAR.fullmatch(row.value):
                values[group][row.value] += 1
    return {"observations": {group: [{"value": value, "count": count} for value, count in counts.most_common(24)]
                              for group, counts in values.items()},
            "parse_error_count": len(errors)}


def polish_source(source: str, edits) -> str:
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    patches = []
    for row, replacement in edits:
        offset = offsets[row.line - 1] + row.column - 1
        if row.line == row.line_offset + 1:
            offset += row.column_offset
        pattern = re.compile(re.escape(row.name) + r"[ \t]*:[ \t]*(" + re.escape(row.value) + r")(?=\s*(?:[;}!]|$))", re.I)
        if match := pattern.match(source, offset):
            start, end = match.span(1)
            patches.append((start, end, replacement))
    for start, end, replacement in sorted(set(patches), reverse=True):
        source = source[:start] + replacement + source[end:]
    return source
