"""Default MCP discovery, resources and workflow registration."""

from functools import wraps
from importlib.resources import files
import inspect
import json

from fastmcp.exceptions import ToolError
from mcp.server.caching import CacheHint
from mcp.types import ToolAnnotations

from . import contract_tools as tools
from .contract import parse, token_css
from .contract_store import Workspace
from .review.evidence import EvidenceError
from .review.isolated import CaptureError

CORE_TOOLS = (
    tools.generate_design_system, tools.load_or_update_design_md, tools.audit_for_slop,
    tools.apply_animation_rules, tools.search_design_references, tools.extract_tokens_from_url_or_code,
    tools.critique_and_polish,
)
CORE_NAMES = frozenset(function.__name__ for function in CORE_TOOLS)
_SKILLS = ("deslop-audit", "animation-decisions", "independent-polish")
_ASSETS = files("design_mcp").joinpath("contracts")


def _asset(*parts):
    return _ASSETS.joinpath(*parts).read_text(encoding="utf-8")


def _guard(function):
    def translate(error):
        if isinstance(error, OSError) and not isinstance(error, UnicodeError):
            return ToolError("The configured workspace or capture could not be accessed. Check its path and permissions.")
        if hasattr(error, "errors"):
            first = error.errors(include_input=False, include_url=False)[0]
            return ToolError(first["msg"])
        return ToolError(str(error))

    if inspect.iscoroutinefunction(function):
        @wraps(function)
        async def call(*args, **kwargs):
            try:
                return await function(*args, **kwargs)
            except (ValueError, OSError, CaptureError, EvidenceError) as error:
                raise translate(error) from None
    else:
        @wraps(function)
        def call(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except (ValueError, OSError, CaptureError, EvidenceError) as error:
                raise translate(error) from None
    # FastMCP inspects the wrapped signature. Resolve forward annotations using the original globals.
    import typing
    call.__annotations__ = typing.get_type_hints(function, include_extras=True)
    return call


def register(server):
    for function in CORE_TOOLS:
        name = function.__name__
        write = name == "load_or_update_design_md"
        network = name in {"audit_for_slop", "extract_tokens_from_url_or_code"}
        server.tool(_guard(function), annotations=ToolAnnotations(
            readOnlyHint=not write, destructiveHint=write, idempotentHint=not (write or network), openWorldHint=network,
        ))

    # FastMCP currently exposes a uniform constructor cache setting. The underlying SDK's
    # method map lets discovery be cacheable without caching live workspace reads.
    server._mcp_server.cache_hints.update(dict.fromkeys(
        ("server/discover", "tools/list", "resources/list", "resources/templates/list", "prompts/list"),
        CacheHint(ttl_ms=60_000, scope="private"),
    ))

    @server.resource("design://workspace/DESIGN.md", mime_type="text/markdown")
    def workspace_design():
        """Read the current DESIGN.md or report its absence."""
        return _workspace_document("DESIGN.md") or ""

    @server.resource("design://workspace/.design", mime_type="text/markdown")
    def workspace_dot_design():
        """Read the current .design file or report its absence."""
        return _workspace_document(".design") or ""

    @server.resource("design://workspace/tokens.css", mime_type="text/css")
    def workspace_tokens():
        """Generate current web token definitions. DESIGN.md takes precedence when both files exist."""
        document = _workspace_document("DESIGN.md") or _workspace_document(".design")
        return token_css(parse(document)) if document else ""

    @server.resource("design://workspace/audit", mime_type="application/json")
    def workspace_audit():
        """Read up to 50 recent transaction diffs and their states."""
        return json.dumps({"transactions": Workspace().reports()}, ensure_ascii=False)

    @server.resource("design://catalog/components", mime_type="application/json")
    def component_catalog():
        """Read source-linked component references and their usage notes."""
        return json.dumps([row for row in tools.reference_catalog() if row["kind"] == "component"], ensure_ascii=False)

    @server.resource("design://contracts/template", mime_type="text/markdown")
    def design_template():
        """Read the starter DESIGN.md with all required token roles."""
        return _asset("DESIGN.template.md")

    @server.resource("design://contracts/example", mime_type="text/markdown")
    def design_example():
        """Read a completed example contract."""
        return _asset("DESIGN.example.md")

    @server.prompt("generate-design-system")
    def system_prompt(brief: str) -> str:
        """Generate or revise a contract before building the interface."""
        return ("Read the configured DESIGN.md if one exists. Call generate_design_system for a new draft. "
                "Resolve the primary task and subject-specific focal decision. "
                "Use load_or_update_design_md to preview changes and show the diff for confirmation. "
                "Use contract tokens for implementation.\n\nBrief:\n" + brief[:4000])

    @server.prompt("critique-ui")
    def critique_prompt(target: str) -> str:
        """Inspect the source and run a fresh independent live critique."""
        return ("Use audit_for_slop on the source and available capture. Run critique_and_polish for bounded edits. "
                "Have a separate reviewer operate the exact candidate at desktop and mobile widths. "
                "Report observed behavior, remaining findings, and blind scores.\n\nTarget:\n" + target[:4000])

    @server.prompt("apply-animation-rules")
    def motion_prompt(interaction: str) -> str:
        """Decide and verify one interaction's motion."""
        return ("Classify purpose, frequency and interruption. Call apply_animation_rules. Open the live interaction "
                "and exercise repeat, reversal, exit and reduced motion.\n\nInteraction:\n" + interaction[:4000])

    for name in _SKILLS:
        _register_skill_resource(server, name)

    # FastMCP 4.1 compatibility keeps the skills available as ordinary resources.
    try:
        from fastmcp.skills import Skill
        from fastmcp.skills.provider import SkillCatalogProvider
    except ImportError:
        return
    server.add_provider(SkillCatalogProvider([
        Skill.from_files({"SKILL.md": _asset("skills", name, "SKILL.md")}) for name in _SKILLS
    ]))


def _workspace_document(file):
    return Workspace().read(file)["markdown"]


def _register_skill_resource(server, name):
    @server.resource(f"design://skills/{name}", name=name, mime_type="text/markdown")
    def skill():
        return _asset("skills", name, "SKILL.md")
