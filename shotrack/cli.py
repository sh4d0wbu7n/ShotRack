"""JSON CLI, independent of Qt and MCP dependencies."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .service import Project, READ, WRITE, execute


def parser():
    cli = argparse.ArgumentParser(prog="shotrack", description=__doc__)
    cli.add_argument("--project", required=True, type=Path)
    cli.add_argument("--write", action="store_true", help="Permit a single mutating command")
    commands = cli.add_subparsers(dest="action", required=True)
    for name in READ + WRITE:
        cmd = commands.add_parser(name.replace("_", "-"))
        if name in ("list_shots", "list_takes", "create_shot", "create_shots", "import_take"):
            cmd.add_argument("--scene", required=True, type=int)
        if name in ("list_takes", "import_take"):
            cmd.add_argument("--shot", required=True, type=int)
        if name in ("get_prompt", "add_comment"):
            cmd.add_argument("--take-id", required=True, type=int)
        if name == "create_shot":
            cmd.add_argument("--number", type=int)
            cmd.add_argument("--description", required=True)
        if name == "create_shots":
            cmd.add_argument("--file", type=Path, required=True, help="JSON array of shot objects")
        if name == "add_comment":
            cmd.add_argument("--body", required=True)
        if name == "import_take":
            cmd.add_argument("--inbox", required=True, type=Path)
            cmd.add_argument("--media", required=True)
            cmd.add_argument("--workflow")
            cmd.add_argument("--prompt", default="")
            cmd.add_argument("--model", default="")
        if name == "export_approved":
            cmd.add_argument("--mode", choices=("rename", "skip"), default="rename")
    return cli


def main():
    args = vars(parser().parse_args())
    try:
        root = args.pop("project").resolve(strict=True)
        inbox = args.pop("inbox", None)
        project = Project(root, args.pop("write"), inbox.resolve(strict=True) if inbox else None)
        action = args.pop("action").replace("-", "_")
        if action == "create_shots":
            args["shots"] = json.loads(args.pop("file").read_text(encoding="utf-8-sig"))
        result = execute(project, action, **args)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
