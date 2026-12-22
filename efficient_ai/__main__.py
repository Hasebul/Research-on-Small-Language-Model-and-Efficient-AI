"""Command line: python -m efficient_ai {build,check,discover}"""
import argparse
import subprocess
import sys

from . import discover
from .data import ROOT, load_all
from .render import build_files
from .validate import check_all, check_nothing_removed


def main(argv=None):
    parser = argparse.ArgumentParser(prog="efficient_ai")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="validate the data and regenerate all pages")
    check = commands.add_parser("check", help="validate the data and confirm the pages are up to date")
    check.add_argument("--base", help="git revision to compare with; fails if a paper was removed since")
    find = commands.add_parser("discover", help="search for new papers and update data/papers.yaml")
    find.add_argument("--days", type=int, help="days to search; by default, since the newest paper in the database")
    find.add_argument("--report", help="write a summary for the pull request to this file")
    args = parser.parse_args(argv)

    if args.command == "discover":
        return discover.run(args.days, args.report)

    db = load_all()
    errors = check_all(db)
    if args.command == "check" and args.base:
        path = "data/papers.yaml"
        # Fails loudly on an unknown revision; an empty listing means the file did not exist yet.
        listed = subprocess.run(["git", "ls-tree", "--name-only", args.base, path], cwd=ROOT,
                                check=True, capture_output=True, text=True).stdout.strip()
        if listed:
            old = subprocess.run(["git", "show", f"{args.base}:{path}"], cwd=ROOT,
                                 check=True, capture_output=True, encoding="utf-8").stdout
            errors += check_nothing_removed(old, db["papers"])
    if not errors:
        for name, content in build_files(db).items():
            path = ROOT / name
            if args.command == "build":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            elif not path.exists() or path.read_text(encoding="utf-8") != content:
                errors.append(f"{name}: out of date; run `python -m efficient_ai build`")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    if not errors:
        print(f"OK: {len(db['papers'])} papers, {len(db['labs'])} labs")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
