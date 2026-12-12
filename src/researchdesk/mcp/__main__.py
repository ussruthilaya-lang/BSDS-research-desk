"""Run the MCP server by hand.

    python -m researchdesk.mcp            stdio, for a Claude Desktop on this Mac (user `anon`); set RD_API_URL
    python -m researchdesk.mcp --http     streamable HTTP on port 8003, as Compose runs it
"""
from __future__ import annotations

import os
import sys

from researchdesk import contracts as c


def main() -> None:
    settings = c.Settings.from_env(os.environ)
    if "--http" in sys.argv:
        import uvicorn

        from researchdesk.mcp.app import create_app

        uvicorn.run(create_app(settings), host="0.0.0.0", port=c.PORTS["mcp"])
    else:
        from researchdesk.mcp.server import build_server

        build_server(settings).run("stdio")


if __name__ == "__main__":
    main()
