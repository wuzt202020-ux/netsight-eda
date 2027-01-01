"""允许直接通过 `python -m netsight.mcp` 启动 NetSight MCP Server。"""

from .server import main

if __name__ == "__main__":
    raise SystemExit(main())
