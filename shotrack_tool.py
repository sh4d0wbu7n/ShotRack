"""Absolute-path launcher for use from another working directory."""
import sys

if __name__ == "__main__":
    if sys.argv[1:2] == ["mcp"]:
        sys.argv.pop(1)
        from shotrack.server import main
    else:
        from shotrack.cli import main
    raise SystemExit(main())
