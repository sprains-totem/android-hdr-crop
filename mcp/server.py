"""Run with python3 mcp/server.py or python3 -m mcp.server."""
if __package__:
    from .easytier_adb_mcp.server import main
else:
    from easytier_adb_mcp.server import main

if __name__ == "__main__":
    raise SystemExit(main())
