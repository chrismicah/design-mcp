import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image
import pytest

from design_mcp.contract import ContractUpdate, digest, markdown, parse, token_css
from design_mcp.contract_audit import audit_source
from design_mcp.contract_store import ConfirmContract, PreviewContract, ReadContract, Workspace
from design_mcp.contract_tools import (
    IndependentReview, Interaction, Screenshot, apply_animation_rules, audit_for_slop, critique_and_polish,
    extract_tokens_from_url_or_code, generate_design_system, load_or_update_design_md, search_design_references,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
EXAMPLE = ROOT / "design_mcp/contracts/DESIGN.example.md"


@pytest.fixture
def contract():
    return parse(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def scope(tmp_path, monkeypatch):
    monkeypatch.setenv("DESIGN_MCP_WORKSPACE", str(tmp_path.resolve()))
    monkeypatch.delenv("DESIGN_MCP_ALLOW_WRITES", raising=False)
    return tmp_path


def commitment(preview, request):
    return ConfirmContract(**(request.model_dump() | {"action": "confirm", "confirmation": preview["confirmation"]}))


def test_contract_validation_and_generated_css(contract):
    assert parse(markdown(contract)) == contract
    with pytest.raises(ValueError, match="must be 0ms"):
        ContractUpdate(tokens={"motion-instant": "200ms"}).apply(contract)
    parse((EXAMPLE.parent / "DESIGN.template.md").read_text())
    assert not audit_source(token_css(contract), "css", contract)[0]
    with pytest.raises(ValueError, match="Missing required tokens"):
        ContractUpdate(tokens={"space-small": None}).apply(contract)
    with pytest.raises(ValueError, match="Invalid CSS token"):
        ContractUpdate(tokens={"color-ink": "url(https://example.com)"}).apply(contract)
    with pytest.raises(ValueError, match="Duplicate"):
        parse(markdown(contract).replace('"version": 1', '"version": 1, "version": 1'))
    with pytest.raises(ValueError, match="one fenced"):
        parse(markdown(contract) * 2)


@pytest.mark.asyncio
async def test_generation_uses_concrete_primary_task_and_bundled_sources():
    draft = await generate_design_system("Tools for a mobile railway ticket", "Riders", "Retrieve the barcode", "mobile")
    assert draft["contract"]["primary_task"] == "Retrieve the barcode"
    assert draft["contract"]["platforms"] == ["web"]
    assert parse(draft["markdown"]).tokens["motion-instant"] == "0ms"
    assert draft["sources"] and draft["checklist"]
    assert search_design_references("dialog focus", "component")["results"][0]["id"] == "shadcn-dialog"


def test_preview_confirmation_undo_and_audit(contract, scope, monkeypatch):
    workspace = Workspace()
    assert not workspace.read("DESIGN.md")["exists"]
    request = PreviewContract(action="preview", reason="Record the initial art direction", rule="contract", create=contract)
    preview = workspace.change(request)
    assert preview["status"] == "preview" and "+# Design contract" in preview["diff"]
    assert list(scope.iterdir()) == []
    with pytest.raises(ValueError, match="Writes are disabled"):
        workspace.change(commitment(preview, request))
    assert list(scope.iterdir()) == []

    monkeypatch.setenv("DESIGN_MCP_ALLOW_WRITES", "1")
    write = workspace.change(commitment(preview, request))
    assert write["status"] == "applied"
    assert workspace.read("DESIGN.md")["sha256"] == write["after_sha256"]
    reference = search_design_references("library", kind="contract")["results"][0]
    assert reference["resource"] == "design://workspace/DESIGN.md" and reference["sha256"] == write["after_sha256"]
    previous = (scope / "DESIGN.md").read_bytes()
    change = PreviewContract(action="preview", reason="Clarify shelf search", rule="primary-task",
                             update=ContractUpdate(primary_task="Find a shelf by barcode"))
    diff = workspace.change(change)
    with pytest.raises(ValueError, match="stale"):
        workspace.change(commitment(diff, change.model_copy(update={"reason": "Change outside the reviewed diff"})))
    updated = workspace.change(commitment(diff, change))
    assert updated["status"] == "applied"
    assert len(workspace.reports()) == 2
    assert not any("before" in receipt for receipt in workspace.reports())
    undo = PreviewContract(action="preview", reason="Restore the original task", rule="undo", undo=updated["id"])
    restored = workspace.change(commitment(workspace.change(undo), undo))
    assert restored["undo_of"] == updated["id"]
    assert (scope / "DESIGN.md").read_bytes() == previous
    remove = PreviewContract(action="preview", reason="Revert creation", rule="undo", undo=write["id"])
    workspace.change(commitment(workspace.change(remove), remove))
    assert not (scope / "DESIGN.md").exists()
    assert len(workspace.reports()) == 4


def test_preserves_existing_prose_and_crlf_when_adopting(contract, scope, monkeypatch):
    monkeypatch.setenv("DESIGN_MCP_ALLOW_WRITES", "1")
    document = scope / ".design"
    before = b"# Working notes\r\n\r\nKeep this guidance.\r\n"
    document.write_bytes(before)
    assert load_or_update_design_md(ReadContract(file=".design"))["contract"] is None
    workspace = Workspace()
    adopt = PreviewContract(action="preview", file=".design", reason="Adopt existing design notes", rule="contract", adopt=contract)
    written = workspace.change(commitment(workspace.change(adopt), adopt))
    assert document.read_bytes().startswith(before)
    assert b"\r\n\x60\x60\x60design-contract\r\n" in document.read_bytes()
    undo = PreviewContract(action="preview", file=".design", reason="Restore original notes", rule="undo", undo=written["id"])
    workspace.change(commitment(workspace.change(undo), undo))
    assert document.read_bytes() == before


def test_existing_bytes_stale_and_parallel_writes(contract, scope, monkeypatch):
    monkeypatch.setenv("DESIGN_MCP_ALLOW_WRITES", "1")
    file = scope / "DESIGN.md"
    file.write_text(markdown(contract))
    workspace = Workspace()
    change = PreviewContract(action="preview", reason="Change the name", rule="identity", update=ContractUpdate(product="New name"))
    preview = workspace.change(change)
    file.write_text(markdown(contract) + "\nExternal change.\n")
    with pytest.raises(ValueError, match="stale"):
        workspace.change(commitment(preview, change))
    assert not (scope / ".design-audit").exists()
    revised = commitment(workspace.change(change), change)

    def try_update():
        try:
            return workspace.change(revised)["status"]
        except ValueError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: try_update(), range(2)))
    assert outcomes.count("applied") == 1 and any("stale" in item for item in outcomes)
    assert "External change." in file.read_text()


def test_symlink_and_nonfile_guards(contract, scope, monkeypatch):
    monkeypatch.setenv("DESIGN_MCP_ALLOW_WRITES", "1")
    target = scope / "other.md"
    target.write_text("untouched")
    (scope / ".design").symlink_to(target)
    workspace = Workspace()
    with pytest.raises(OSError):
        workspace.read(".design")
    os.mkfifo(scope / "DESIGN.md")
    with pytest.raises(ValueError, match="regular"):
        workspace.read("DESIGN.md")
    (scope / "DESIGN.md").unlink()
    request = PreviewContract(action="preview", reason="Save", rule="test", create=contract)
    preview = workspace.change(request)
    (scope / ".design-audit").symlink_to(scope, target_is_directory=True)
    with pytest.raises(OSError):
        workspace.change(commitment(preview, request))
    assert not (scope / "DESIGN.md").exists() and target.read_text() == "untouched"


def test_recover_interrupted_journal(contract, scope, monkeypatch):
    monkeypatch.setenv("DESIGN_MCP_ALLOW_WRITES", "1")
    request = PreviewContract(action="preview", reason="Save", rule="test", create=contract)
    workspace = Workspace()
    write = workspace.change(commitment(workspace.change(request), request))
    log = scope / ".design-audit" / (write["id"] + ".json")
    record = json.loads(log.read_text())
    record["status"] = "pending"
    log.write_text(json.dumps(record))
    update = PreviewContract(action="preview", reason="Next change", rule="test", update=ContractUpdate(product="New title"))
    workspace.change(commitment(workspace.change(update), update))
    assert json.loads(log.read_text())["status"] == "applied"


@pytest.mark.asyncio
async def test_good_and_sloppy_inputs(contract):
    good, sloppy = [(FIXTURES / f"contract-{name}.html").read_text() for name in ("good", "sloppy")]
    pass_result = await audit_for_slop(good, contract=contract)
    assert pass_result["status"] == "needs-live-review" and pass_result["findings"] == []
    poor_result = await audit_for_slop(sloppy, contract=contract)
    rules = {item["rule"] for item in poor_result["findings"]}
    assert {"brand-font", "purple-blue-gradient", "rounded-shadow", "card-in-card", "motion-all",
            "unlabeled-control", "token-literal", "icon-tile", "reduced-motion"} <= rules
    assert all(item["fix"] and item["line"] for item in poor_result["findings"])


@pytest.mark.asyncio
async def test_extraction_and_drift(contract):
    source = """:root { --color-canvas: #010101; }
    main { color: var(--color-missing, red); background: rgb(255, 255, 255);
           transition: opacity var(--motion-feedback) cubic-bezier(.2,.7,.2,1); padding: 13px; }"""
    findings = (await audit_for_slop(source, "css", contract=contract))["findings"]
    assert {"token-drift", "token-literal", "reduced-motion"} <= {item["rule"] for item in findings}
    assert not any(item["rule"] == "motion-layout" for item in findings)
    extracted = await extract_tokens_from_url_or_code(source)
    assert any(row["value"] == "13px" for row in extracted["observations"]["space"])
    with pytest.raises(ValueError, match="Choose exactly one"):
        await extract_tokens_from_url_or_code(source, url="https://example.com")


@pytest.mark.asyncio
async def test_screenshot_only_reports_pixel_coverage(contract):
    image = Image.new("RGB", (21, 13), "#176b73")
    data = BytesIO()
    image.save(data, format="PNG")
    screenshot = Screenshot(png_base64=base64.b64encode(data.getvalue()).decode())
    result = await audit_for_slop(screenshot=screenshot, contract=contract)
    assert result["coverage"]["screenshot"]["width"] == 21
    assert result["coverage"]["screenshot"]["palette_sample"][0]["value"] == "#176b73"
    assert result["status"] == "needs-live-review"
    with pytest.raises(ValueError, match="complete PNG"):
        await audit_for_slop(screenshot=Screenshot(png_base64="broken"))


def test_animation_rules_preserve_semantics():
    common = {"component": "Result row", "trigger": "Save changes"}
    instant = apply_animation_rules(Interaction(purpose="confirm", frequent=True, **common))
    assert instant["choice"] == "instant" and not instant["properties"]
    for purpose, choice, params in [
        ("confirm", "CSS transition", {}), ("enter", "@starting-style", {}),
        ("exit", "CSS transition with mounted exit", {}),
        ("orient", "WAAPI", {"needs_sequence": True}),
        ("orient", "Motion", {"needs_sequence": True, "existing_motion_runtime": True}),
        ("confirm", "SwiftUI value animation", {"platform": "swiftui"}),
    ]:
        result = apply_animation_rules(Interaction(purpose=purpose, **common, **params))
        assert result["choice"] == choice
        assert set(result["properties"]) <= {"transform", "opacity"}
        assert result["duration_token"].startswith("motion-")
        assert result["implementation"] and result["reduced_motion"] and result["interruption"]


def test_polish_has_diff_and_requires_hash_bound_review(contract):
    source = f"<style> main {{ padding: {contract.tokens['space-large']}; }} </style><main>Library</main>"
    result = critique_and_polish(source, contract)
    assert result["status"] == "awaiting-independent-review"
    assert "padding: var(--space-large)" in result["polished_source"]
    assert result["diff"] and result["findings"] == []
    review = IndependentReview(reviewer="Independent fixture reviewer", mode="fresh-context",
                               source_sha256=result["source_sha256"], contract_sha256=result["contract_sha256"],
                               outcome="pass", evidence="Fixture only", interaction_observed="Fixture action",
                               mobile_observed="390 CSS px", keyboard_observed="Keyboard fixture",
                               reduced_motion_observed="Reduced motion fixture", high_contrast_observed="Contrast fixture")
    assert critique_and_polish(source, contract, independent_review=review)["status"] == "review-attested"
    different = critique_and_polish(source + "\n<!-- different candidate -->", contract, independent_review=review)
    assert different["review"] is None and different["status"] == "awaiting-independent-review"
    assert different["source_sha256"] == digest(different["polished_source"])


def test_last_moment_edit_is_retained(contract, scope, monkeypatch):
    from design_mcp import contract_store

    monkeypatch.setenv("DESIGN_MCP_ALLOW_WRITES", "1")
    document = scope / "DESIGN.md"
    before = markdown(contract)
    document.write_text(before)
    workspace = Workspace()
    change = PreviewContract(action="preview", reason="Change title", rule="identity",
                             update=ContractUpdate(product="New title"))
    approved = commitment(workspace.change(change), change)
    real_rename = contract_store._rename
    called = False

    def save_race(*args, **kwargs):
        nonlocal called
        if not called:
            called = True
            document.write_text(before + "\nEditor saved between check and exchange.\n")
        return real_rename(*args, **kwargs)

    monkeypatch.setattr(contract_store, "_rename", save_race)
    with pytest.raises(ValueError, match="changed during confirmation"):
        workspace.change(approved)
    assert "Editor saved between check and exchange." in document.read_text()
    assert workspace.reports()[0]["status"] == "aborted"


def test_high_contrast_variant_and_unrelated_media_cannot_clear_findings(contract):
    custom = ContractUpdate(tokens={"color-ink": "#112233", "color-contrast-ink": "#ffffff",
                                    "color-contrast-canvas": "#080808"}).apply(contract)
    source = token_css(custom) + "main { color: #112233; }"
    result = critique_and_polish(source, custom, "css")
    assert result["polished_source"] == source
    assert any(row["rule"] == "token-literal" for row in result["findings"])
    for media in ("not (prefers-reduced-motion: reduce) {}", "(prefers-reduced-motion: reduce) {}",
                  "(prefers-reduced-motion: reduce) { aside { transition: none; } }"):
        motion = "main { transition: opacity var(--motion-feedback); } @media " + media
        assert "reduced-motion" in {row["rule"] for row in audit_source(motion, "css", custom)[0]}
