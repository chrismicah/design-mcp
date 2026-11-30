"""Verify modern stdio without a handshake, then confirm compatibility in a fresh process."""

import asyncio
import hashlib
import json
import os
import sys
from tempfile import TemporaryDirectory
from pathlib import Path


MODERN = "2026-07-28"
LEGACY = "2025-11-25"
SKILLS = "io.modelcontextprotocol/skills"
TOOLS = {
    "generate_design_system", "load_or_update_design_md", "audit_for_slop", "apply_animation_rules",
    "search_design_references", "extract_tokens_from_url_or_code", "critique_and_polish",
}


class Wire:
    def __init__(self, process, *, modern):
        self.process = process
        self.next_id = 1
        self.modern = modern

    async def call(self, method, params=None, *, error=False, capabilities=None):
        args = params or {}
        if self.modern:
            args = args | {"_meta": {
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientInfo": {"name": "design-mcp-portability-probe", "version": "1"},
                "io.modelcontextprotocol/clientCapabilities": capabilities or {},
            }}
        request_id = self.next_id
        self.next_id += 1
        self.process.stdin.write((json.dumps({
            "jsonrpc": "2.0", "id": request_id, "method": method, "params": args,
        }) + "\n").encode())
        await self.process.stdin.drain()
        line = await asyncio.wait_for(self.process.stdout.readline(), 10)
        assert line, f"Server stopped before replying to {method}"
        reply = json.loads(line)
        assert reply["id"] == request_id, reply
        return reply["error" if error else "result"]

    async def initialized(self):
        self.process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        await self.process.stdin.drain()


async def verify(command, args, env, *, modern):
    process = await asyncio.create_subprocess_exec(
        command, *args, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        limit=4 * 1024 * 1024,
    )
    try:
        wire = Wire(process, modern=modern)
        if modern:
            discovery = await wire.call("server/discover")
            assert MODERN in discovery["supportedVersions"] and discovery["ttlMs"] > 0
        else:
            init = await wire.call("initialize", {
                "protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "older-client", "version": "1"},
            })
            assert init["protocolVersion"] == LEGACY
            await wire.initialized()
        listing = await wire.call("tools/list")
        assert {tool["name"] for tool in listing["tools"]} == TOOLS
        assert all(tool["inputSchema"]["additionalProperties"] is False and "outputSchema" in tool
                   for tool in listing["tools"])
        if modern:
            assert listing["ttlMs"] > 0 and listing["cacheScope"] == "private"
        fallback = await wire.call("resources/read", {"uri": "design://skills/deslop-audit"})
        assert "Deslop an interface" in fallback["contents"][0]["text"]
        mutable = await wire.call("resources/read", {"uri": "design://workspace/DESIGN.md"})
        assert not mutable.get("ttlMs")
        result = await wire.call("tools/call", {"name": "search_design_references", "arguments": {"query": "dialog"}})
        assert result["structuredContent"]["results"][0]["id"] == "shadcn-dialog"
        validation = await wire.call("tools/call", {
            "name": "search_design_references", "arguments": {"query": "dialog", "limit": "1", "extra": True},
        })
        assert validation["isError"] and validation["content"][0]["type"] == "text"
        assert (await wire.call("design-mcp/unknown", error=True))["code"] == -32601

        skills = modern and SKILLS in discovery["capabilities"].get("extensions", {})
        if skills:
            opted_in = {"extensions": {SKILLS: {}}}
            listed = await wire.call("skills/list", capabilities=opted_in)
            assert {entry["frontmatter"]["name"] for entry in listed["skills"]} == {
                "deslop-audit", "animation-decisions", "independent-polish",
            }
            skill = await wire.call("skills/get", {"uri": "skill://deslop-audit/SKILL.md"}, capabilities=opted_in)
            entry = skill["skill"]["resources"][0]
            body = await wire.call("resources/read", {"uri": entry["uri"]}, capabilities=opted_in)
            raw = body["contents"][0]["text"].encode()
            assert entry["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest()
            assert entry["size"] == len(raw)
        return bool(skills)
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 10)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            raise


async def main():
    command = sys.argv[1] if len(sys.argv) > 1 else sys.executable
    args = sys.argv[2:] or ["-m", "design_mcp.cli", "serve"]
    with TemporaryDirectory(prefix="design-mcp-protocol-") as path:
        env = os.environ | {"DESIGN_MCP_SURFACE": "contract", "DESIGN_MCP_WORKSPACE": str(Path(path).resolve()),
                            "DESIGN_MCP_ALLOW_WRITES": "0", "FASTMCP_SHOW_SERVER_BANNER": "false"}
        skills = await verify(command, args, env, modern=True)
        await verify(command, args, env, modern=False)
    print(f"PASS contract protocol — modern {MODERN}, handshake {LEGACY}, strict errors, private list cache, "
          f"uncached workspace reads, {'Skills manifests and fallback' if skills else 'Skills resource fallback'}")


if __name__ == "__main__":
    asyncio.run(main())
