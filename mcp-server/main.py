# mcp-server/main.py
import json
import os
from pathlib import Path
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

MESSAGES = {
    "success": "MCP Python server running!",
    "error": "MCP Python server failed",
}

app = Server("lit-flow-mcp")

@app.list_tools()
async def list_tools():
    return [
        Tool(
            name="books.get_chunk",
            description="Get a chunk of text from a public-domain literary work",
            inputSchema={
                "type": "object",
                "properties": {
                    "text_id": {"type": "string", "description": "Filename without .txt"},
                    "chunk_id": {"type": "integer", "description": "Which chunk to retrieve"},
                },
                "required": ["text_id", "chunk_id"],
            },
        ),
        Tool(
            name="user.read_history",
            description="Read the user's reading history",
            inputSchema={
                "type": "object",
                "properties": {
                    "user_id": {"type": "string", "description": "User identifier"},
                },
                "required": ["user_id"],
            },
        ),
    ]

@app.call_tool()
async def call_tool(name, arguments):
    datasets_dir = Path(__file__).parent.parent / "datasets" / "texts"

    if name == "books.get_chunk":
        text_id = arguments["text_id"]
        chunk_id = int(arguments["chunk_id"])
        text_file = datasets_dir / f"{text_id}.txt"

        if not text_file.exists():
            return [TextContent(type="text", text=f"Error: {text_file} not found")]

        with open(text_file) as f:
            full_text = f.read()

        # Simple chunking by sentences
        sentences = [s.strip() for s in full_text.replace("\n", " ").split(".") if s.strip()]
        chunk_size = max(1, len(sentences) // 3)
        start = chunk_id * chunk_size
        end = start + chunk_size
        chunk = ". ".join(sentences[start:end]) + "."

        return [TextContent(type="text", text=chunk)]

    elif name == "user.read_history":
        user_id = arguments["user_id"]
        history_file = Path(__file__).parent.parent / "datasets" / "history" / f"{user_id}.json"

        if not history_file.exists():
            return [TextContent(type="text", text=json.dumps({"user_id": user_id, "sessions": []}))]

        with open(history_file) as f:
            history = json.load(f)

        return [TextContent(type="text", text=json.dumps(history))]

    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]

if __name__ == "__main__":
    print(MESSAGES["success"])
    import asyncio
    asyncio.run(stdio_server(app))
