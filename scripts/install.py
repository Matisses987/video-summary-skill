#!/usr/bin/env python3
"""Cross-harness installer and uninstaller for video-summary-skill."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path


TARGETS = (
    "antigravity-plugin",
    "antigravity-skill",
    "claude",
    "codex",
    "cursor",
    "opencode",
    "gemini-cli",
    "project",
)

SKILL_ITEMS = ("SKILL.md", "scripts/video_prep.py", "references")


def repo_root() -> Path:
    """Return repository root directory."""
    return Path(__file__).resolve().parent.parent


def resolve_destination(target: str, root_dir: Path, project_dir: str | None) -> Path:
    """Resolve installation destination directory for the chosen harness."""
    if target == "project":
        if not project_dir:
            raise ValueError("--dir is required when --target is 'project'.")
        return Path(project_dir).expanduser().resolve() / ".agents" / "skills" / "video-summary"

    mapping = {
        "antigravity-plugin": root_dir / ".gemini" / "config" / "plugins" / "video-summary",
        "antigravity-skill": root_dir / ".gemini" / "config" / "skills" / "video-summary",
        "claude": root_dir / ".claude" / "skills" / "video-summary",
        "codex": root_dir / ".codex" / "skills" / "video-summary",
        "cursor": root_dir / ".cursor" / "skills" / "video-summary",
        "opencode": root_dir / ".config" / "opencode" / "skills" / "video-summary",
        "gemini-cli": root_dir / ".gemini" / "skills" / "video-summary",
    }
    return mapping[target]


def copy_skill_bundle(src_root: Path, dest_skill_dir: Path, dry_run: bool) -> list[str]:
    """Copy SKILL.md, scripts/video_prep.py, and references/ to dest_skill_dir."""
    actions: list[str] = []
    if dry_run:
        actions.append(f"[dry-run] mkdir -p {dest_skill_dir}")
    else:
        dest_skill_dir.mkdir(parents=True, exist_ok=True)

    for rel in SKILL_ITEMS:
        src = src_root / rel
        dst = dest_skill_dir / rel
        if not src.exists():
            raise FileNotFoundError(f"Missing source asset: {src}")
        if src.is_dir():
            actions.append(f"copy dir {src} -> {dst}")
            if not dry_run:
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(
                    src,
                    dst,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
        else:
            actions.append(f"copy file {src} -> {dst}")
            if not dry_run:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                if dst.suffix == ".py":
                    dst.chmod(dst.stat().st_mode | 0o111)
    return actions


def install_target(
    target: str,
    root_dir: Path,
    project_dir: str | None,
    uninstall: bool,
    dry_run: bool,
) -> list[str]:
    """Install or uninstall video-summary for the requested harness target."""
    src_root = repo_root()
    dest = resolve_destination(target, root_dir, project_dir)
    actions: list[str] = []

    if uninstall:
        actions.append(f"remove {dest}")
        if not dry_run and dest.exists():
            shutil.rmtree(dest)
        return actions

    if target == "antigravity-plugin":
        if dry_run:
            actions.append(f"[dry-run] mkdir -p {dest}")
        else:
            if dest.exists():
                shutil.rmtree(dest)
            dest.mkdir(parents=True, exist_ok=True)

        for rel in ("plugin.json", "assets"):
            src = src_root / "plugin" / rel
            dst = dest / rel
            if src.is_dir():
                actions.append(f"copy dir {src} -> {dst}")
                if not dry_run:
                    shutil.copytree(src, dst)
            else:
                actions.append(f"copy file {src} -> {dst}")
                if not dry_run:
                    shutil.copy2(src, dst)

        actions.extend(copy_skill_bundle(src_root, dest / "skills" / "video-summary", dry_run))
    else:
        if not dry_run and dest.exists():
            shutil.rmtree(dest)
        actions.extend(copy_skill_bundle(src_root, dest, dry_run))

    return actions


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install or uninstall video-summary-skill for supported AI harnesses."
    )
    parser.add_argument(
        "--target",
        choices=TARGETS,
        default="antigravity-plugin",
        help="Target harness to install for (default: antigravity-plugin).",
    )
    parser.add_argument(
        "--dir",
        default=None,
        help="Project root path (required when --target project).",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Override home root directory (primarily for isolated testing).",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove the installed skill or plugin from the target location.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without writing or deleting files.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    root_dir = Path(args.root).expanduser().resolve() if args.root else Path.home()
    try:
        actions = install_target(
            target=args.target,
            root_dir=root_dir,
            project_dir=args.dir,
            uninstall=args.uninstall,
            dry_run=args.dry_run,
        )
        for act in actions:
            print(act)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
