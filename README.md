# Design MCP

Give a coding agent a `DESIGN.md` contract with named tokens, a concrete interface direction, and checks it can run before shipping. Design MCP drafts the contract, audits supplied CSS and markup, and shows a diff before saving a change.

## Install

Install the 0.2 development build on macOS with Python 3.10–3.13.

```bash
uv tool install --force 'git+https://github.com/chrismicah/design-mcp.git@15d3369e3663ce5eac9814588c5c6d436ba6e653'
# or
pipx install --force 'git+https://github.com/chrismicah/design-mcp.git@15d3369e3663ce5eac9814588c5c6d436ba6e653'
design-mcp doctor
```

Use `.` as the install source from a local checkout. Add `--python 3.13` to select an installed interpreter.

This package uses Python and ships a native console entry point. Use `uvx --from . design-mcp serve` for an on-demand launch from the source directory. A published npm package for `npx` is unavailable. The default server works offline for contract, source, and catalog operations and needs no API key.

### Claude Code

```bash
claude mcp add design-mcp -s user -- design-mcp serve
claude mcp get design-mcp
```

### Codex

```toml
[mcp_servers.design-mcp]
command = "design-mcp"
args = ["serve"]
default_tools_approval_mode = "writes"
```

### Claude Desktop and Cursor

Put this entry in Claude Desktop’s `claude_desktop_config.json` or Cursor’s `.cursor/mcp.json`. If the client uses a different PATH, use the absolute executable printed by `command -v design-mcp`.

```json
{
  "mcpServers": {
    "design-mcp": {
      "command": "design-mcp",
      "args": ["serve"],
      "env": {
        "DESIGN_MCP_WORKSPACE": "/absolute/path/to/your/project"
      }
    }
  }
}
```

The workspace path is optional for generation and source analysis. Set it to a canonical absolute directory for project file access. In Codex, assign it under `[mcp_servers.design-mcp.env]`. In Claude Code, add `-e DESIGN_MCP_WORKSPACE=/absolute/path/to/your/project` before `--`. Use `design-mcp doctor` and reconnect after replacing an installation. The contract profile lists seven tools.

## Workflow

> Build a shelf locator for library staff. They scan a return and need to see the correct shelf immediately. Make a design contract, show the diff, then audit the draft and give me a live-review checklist.

1. Call `generate_design_system` with the brief, audience, primary task, and optional reference URLs or PNGs. It returns Markdown, a structured contract, CSS tokens, and source-linked rationale. Review supplied links in the browser before applying their visual choices. PNG evidence includes sampled colors and dimensions.
2. Read the existing contract with `load_or_update_design_md`. Preview `create`, `adopt`, `update`, or `undo`. Use `adopt` to add the versioned block while preserving an existing Markdown document. Review the diff before repeating the same request with `action: "confirm"` and the returned confirmation value.
3. Use semantic tokens for color, typography, spacing, corners, elevation, and motion. Run `audit_for_slop` on HTML or JSX and the compiled CSS. The audit reports literal values, token drift, generic type and gradients, nested cards, decorative icon tiles, labels, and motion. A named exception includes a design reason. Browser evidence is needed for visual hierarchy, focus, reflow, and actual contrast.
4. Run `critique_and_polish` for conservative token substitutions and a second source audit. Apply the diff in your editor. Give a fresh agent the exact live candidate and ask it to use the main action and recovery flow at desktop and mobile widths. Record keyboard, reduced motion, and contrast evidence with the supplied hashes.

| Tool | Use it for | Result |
| --- | --- | --- |
| `generate_design_system` | Start a contract from a product and task | Token roles, Markdown, CSS, rationale, sources |
| `load_or_update_design_md` | Read or change the workspace contract | Exact diff, before and after hashes, transaction receipt |
| `audit_for_slop` | Inspect supplied source, public URL or PNG | Prioritized findings, fixes, evidence and gaps |
| `apply_animation_rules` | Decide whether and how one interaction moves | Purpose, smallest suitable implementation, property and timing tokens, interruption and accessible behavior |
| `search_design_references` | Find local contracts, design directions, and component pointers | Ranked source-linked records |
| `extract_tokens_from_url_or_code` | Examine authored values or sampled computed styles | Grouped values and counts, with coverage |
| `critique_and_polish` | Review and patch an explicitly supplied source | Candidate, diff, new findings, and independent review handoff |

Try “Audit this dialog’s compiled CSS against `DESIGN.md`. Show each hardcoded visual value and name the token to use.” A fixed padding value appears as `token-literal`, with a source line and a replacement. The compliant library-return fixture has zero source findings and reports `needs-live-review`. [Sloppy fixture](tests/fixtures/contract-sloppy.html) · [Token-backed fixture](tests/fixtures/contract-good.html)

Try “Should a shelf-result row move when the barcode scan succeeds? Staff scan repeatedly.” The motion tool returns an instant result for frequent confirmation. For useful motion it starts with CSS or a native value animation, then chooses entry styles, WAAPI, or installed Motion when the interaction merits them. The guidance limits animated properties to opacity and transforms and covers reduced motion, interruption, and exit focus.

### Read and change a contract

Reads and previews leave the project untouched. Enable writes for a specific trusted workspace with `DESIGN_MCP_ALLOW_WRITES=1`. Before confirming, review the diff and its reason and rule. The confirmation binds the current file bytes, proposed bytes, and workspace. If the file changes, request a fresh preview.

The server writes transaction records in `.design-audit/`. They contain before and after snapshots so you can preview and confirm an undo. Treat them as project-local history and exclude them from shared source control if the contract is private. macOS and Linux guarded writes require a filesystem with atomic exchange support. If an editor races a write and automatic recovery cannot safely finish, the receipt identifies the staged recovery file.

### Resources and prompts

Use `design://workspace/DESIGN.md`, `design://workspace/.design`, `design://workspace/tokens.css`, `design://workspace/audit`, and `design://catalog/components` in MCP clients that expose resources. The bundled [starter](design_mcp/contracts/DESIGN.template.md) and [worked example](design_mcp/contracts/DESIGN.example.md) are also available through resources.

Choose `generate-design-system`, `critique-ui`, or `apply-animation-rules` from the prompt list. FastMCP versions that support MCP Skills advertise three workflows. Clients can also read the same instructions under `design://skills/deslop-audit`, `design://skills/animation-decisions`, and `design://skills/independent-polish`. Discovery uses 2026-07-28 stdio and older handshake clients can use the core surface.

Set `DESIGN_MCP_ALLOW_URL_CAPTURE=1` to enable passive public URL capture in the contract tools. It uses a disposable Chrome profile and returns measured evidence from one viewport. Source checks cover supported CSS declarations and markup heuristics. Dynamic JS styles, broader visual judgment, app behavior, and native accessibility require independent evidence. [Implementation audit](AUDIT.md#contract-server-audit)

## Review an existing interface

- **Measure the current Chrome tab or a pasted URL.** Load the folder printed by `design-mcp review --extension-path` as an unpacked extension and connect its local host once. Use **Review this page** for the active tab or **Review URL** for a pasted public address. Both paths save a masked capture. The popup reports measured overflow, covered controls, and contrast on flat backgrounds. After upgrading, reload the extension from the installed path and reconnect the local host. [Extension setup](design_mcp/review/README.md#set-up-the-extension)
- **Ask a vision-capable MCP client for a design critique.** Add `--review` to the installed server's `serve` arguments. Reconnect and use `review_page` to give the model a masked screenshot and layout facts. Connect Playwriter so the agent can also perform a visitor task and compare the resulting screens. [Setup and example prompt](design_mcp/review/README.md#visual-critique-and-a-live-task)
- **Capture both widths from the terminal.** With Playwriter 0.12.0 installed, run `design-mcp review https://example.com --playwriter`. The command uses a separate Chrome profile, checks the page at 1440 and 390 CSS px, and saves a local preview. [Browser setup](design_mcp/review/README.md)
- **Your SwiftUI or Electron app.** Copy the matching exporter from this repository into your UI test project. The Swift exporter needs an XCTest target. The Electron exporter reads a supplied BrowserWindow. Run `design-mcp review-app capture.json` to check recorded clipping and hittability. Keep raw desktop screenshots local, or redact visible input values before sharing. [Swift exporter](integrations/desktop/SwiftCapture.swift) · [Electron exporter](integrations/desktop/electron.mjs)

## Compatibility

The default `contract` surface serves the seven tools above. Set `DESIGN_MCP_SURFACE=v2` for `direct`, `react`, and `check`. Use `legacy` for the 14 historical tools, or `both` for v2 and legacy together. These compatibility profiles use their original behavior. In the legacy search, request `visual_recipes` or `design_system` explicitly in `fields` to include the corresponding guidance.

The package requires Python 3.10 or later. Python 3.10 selects FastMCP 4.1.8. Python 3.11 and later select the 4.2 patch series starting at 4.2.4. [FastMCP 4.1.8](https://pypi.org/project/fastmcp/4.1.8/) · [FastMCP 4.2.4](https://pypi.org/project/fastmcp/4.2.4/)

Reviewed directions work offline. A checkout or older installation with the bundled pattern corpus uses its local copy. In a slim installation, the first tool call that needs historical patterns fetches 10,092,399 bytes from a pinned Git commit and verifies SHA-256 `dd51bf8db34f9295253b846ee8719cfd9b76b775ff029f591e49d9e7d16806a5`. Later calls use the local cache. [Pinned pattern corpus](https://github.com/chrismicah/design-mcp/blob/82fe6e3749acccf80aecfd523e531be4302865e3/design_mcp/data/patterns.json)

Plain `design-mcp doctor` works offline and checks the selected tool surface. In a legacy mode it also checks the corpus and local cache. Run `design-mcp doctor --repair` to prepare that cache before going offline or to replace a corrupt copy. Repair uses a verified bundle when available and otherwise needs access to the pinned download.

The new direction library and the historical pattern data have separate roles. Historical metadata may be templated, incomplete, or missing its original screenshot. Treat source records as review inputs. The directions carry observable source evidence or clearly labelled hypotheses. The direction and results can be checked separately.

### Existing source-checkout configurations

`python /path/to/design-mcp/server.py` still launches the 14-tool compatibility server. It uses the same implementation as the installed command. To move an existing configuration to the package, set `DESIGN_MCP_SURFACE=legacy` and use `design-mcp serve`. Use `both` to add the three direction tools. Old root-level `models` imports move to `design_mcp.models`.

The optional historical maintenance scripts write to `data/`. Run `python3 scripts/stage_legacy_data.py` from a source checkout before running those scripts. It seeds missing files from the verified snapshot and preserves any existing work. The MCP and review tools read their package resources independently.

## Verification

The pinned 0.2 build passed all seven contract calls, including confirmed write and undo. Codex called the installed tools, Claude Code connected via stdio, and Cursor Agent CLI listed all seven. Hosted fixtures passed for Chrome active-tab and pasted-URL review, SwiftUI, and Electron. Ventura dependency resolution passed for both architectures. Fresh Ventura runtime and local GUI walkthroughs remain open. [Verification and limits](evidence/contract-server/) · [Visual benchmark](EVALS.md#contract-server-verification)

In a matched blind browser test, the library-return UI scored 7.95 desktop and 7.60 mobile with Design MCP, versus 8.30 and 7.95 without it. The result fell below the 9.5 release threshold. [Benchmark](EVALS.md#night-shift-returns)

## Verify locally

From a source checkout with an active virtual environment, install the test dependencies and run the suites.

```bash
python -m pip install -e . pytest pytest-asyncio
python -m pytest tests evals
python scripts/smoke_design_mcp.py design-mcp serve
python scripts/verify_contract_protocol.py design-mcp serve
```

The smoke script exercises every tool in the selected mode. Set `DESIGN_MCP_SURFACE` to verify each mode. [Live smoke](SMOKE-RECEIPTS.md) · [Baseline](evidence/baseline/README.md) · [Comparison](evidence/rebuild/comparison/README.md) · [Corpus audit](CONTENT-AUDIT.md)

The development harness covers visual review, Playwriter setup, GPT Computer Use acceptance, and recurring public source discovery. [Development harness](DESIGN-HARNESS.md) · [Connect Playwriter](evals/v1/README.md#connect-playwriter) · [Release gates](RELEASE-GOAL.md#current-install-candidate)
