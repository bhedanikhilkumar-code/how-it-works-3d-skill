#!/usr/bin/env python3
"""Install Professor Of How Skill for Claude Code or Google Antigravity."""
from __future__ import annotations
import argparse
import shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skill" / "professor-of-how-skill"

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", choices=("claude-code", "antigravity"), required=True)
    parser.add_argument("--scope", choices=("global", "project"), default="global")
    parser.add_argument("--project", type=Path, help="Project root; required with --scope project")
    args = parser.parse_args()
    if args.scope == "project" and args.project is None:
        parser.error("--project is required with --scope project")
    if args.scope == "global":
        base = Path.home() / (".claude/skills" if args.agent == "claude-code" else ".gemini/antigravity/skills")
    else:
        project = args.project.expanduser().resolve()
        base = project / (".claude/skills" if args.agent == "claude-code" else ".agents/skills")
    destination = base / "professor-of-how-skill"
    if not SOURCE.is_dir():
        parser.error(f"skill source not found: {SOURCE}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SOURCE, destination, dirs_exist_ok=True)
    print(f"Installed Professor Of How Skill to {destination}")
    print("Refresh or restart your agent if it does not discover the skill automatically.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
