"""Obsidian MCP Server — search your vault from any MCP client.

Minimal viable MCP server that exposes one tool: search_vault.
Configure OBSIDIAN_VAULT_PATH environment variable, then point any
MCP client (Claude Desktop, Cursor, etc.) at this server.

Usage:
    OBSIDIAN_VAULT_PATH=/path/to/vault python server.py
"""

import asyncio
import os
import re
from pathlib import Path

from mcp.server import Server
from mcp import stdio_server, types

# ── Config ─────────────────────────────────────────────────────────────

SKIP_DIRS = {".obsidian", ".trash", ".git", ".vscode", ".idea", "node_modules"}
CONTEXT_CHARS = 80  # characters around each match for snippet

# ── Search ─────────────────────────────────────────────────────────────


def _search_file(query: str, filepath: Path) -> dict | None:
    """Search a single markdown file for query. Returns result dict or None."""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None

    pattern = re.compile(re.escape(query), re.IGNORECASE)
    lines = content.split("\n")
    matches: list[str] = []
    for line in lines:
        if pattern.search(line):
            clean = line.strip()
            # truncate long lines
            if len(clean) > 200:
                clean = clean[:200] + "..."
            matches.append(clean)

    if not matches:
        return None

    return {
        "file": str(filepath),
        "lines": matches[:5],
        "match_count": len(matches),
    }


def search_vault(query: str, max_results: int = 10) -> list[dict]:
    """Walk vault directory, search all .md files, return top results."""
    vault_path = os.environ.get("OBSIDIAN_VAULT_PATH", "")
    if not vault_path:
        raise ValueError("OBSIDIAN_VAULT_PATH environment variable is not set")

    root = Path(vault_path).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Vault path does not exist or is not a directory: {root}")

    results: list[dict] = []
    for md_file in root.rglob("*.md"):
        # skip hidden / special directories
        parts = set(md_file.relative_to(root).parts)
        if parts & SKIP_DIRS:
            continue

        result = _search_file(query, md_file)
        if result:
            result["file"] = str(md_file.relative_to(root))
            results.append(result)

    results.sort(key=lambda r: r["match_count"], reverse=True)
    return results[:max_results]


def _format_results(results: list[dict]) -> str:
    if not results:
        return "No matches found in your Obsidian vault."

    lines = [f"Found {len(results)} note(s) matching your query:\n"]
    for i, r in enumerate(results, 1):
        lines.append(f"### {i}. {r['file']} ({r['match_count']} matches)")
        for match in r["lines"]:
            lines.append(f"- {match}")
        lines.append("")
    return "\n".join(lines)


# ── MCP Server ─────────────────────────────────────────────────────────

server = Server("obsidian-mcp")


@server.list_tools()
async def handle_list_tools(
    request: types.ListToolsRequest,
) -> types.ListToolsResult:
    return types.ListToolsResult(
        tools=[
            types.Tool(
                name="search_vault",
                description=(
                    "Search your Obsidian vault for notes containing the given query. "
                    "Returns matching file names and content snippets ranked by match count. "
                    "Use this when you want to find what notes mention a specific topic, "
                    "person, concept, or keyword."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The search term or phrase to look for in your notes.",
                        },
                        "max_results": {
                            "type": "integer",
                            "description": "Maximum number of results to return (default: 10).",
                            "default": 10,
                        },
                    },
                    "required": ["query"],
                },
            )
        ]
    )


@server.call_tool()
async def handle_call_tool(
    name: str, arguments: dict | None
) -> list[types.TextContent]:
    if name != "search_vault":
        raise ValueError(f"Unknown tool: {name}")

    args = arguments or {}
    query = args.get("query", "")
    max_results = args.get("max_results", 10)

    if not query:
        return [types.TextContent(type="text", text="Error: query is required.")]

    try:
        results = search_vault(query, max_results)
        output = _format_results(results)
    except ValueError as e:
        output = f"Error: {e}"

    return [types.TextContent(type="text", text=output)]


# ── Entry Point ────────────────────────────────────────────────────────


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
