"""Run the analyzer from a terminal: python -m py_builder.analyzer <folder>."""

from __future__ import annotations

import json
import sys

from . import analyze_project


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Usage: python -m py_builder.analyzer <project folder>", file=sys.stderr)
        return 2
    try:
        result = analyze_project(args[0])
    except NotADirectoryError as error:
        print(error, file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "profile": result.profile.to_dict(),
                "entry_candidates": [c.path for c in result.entry_candidates],
                "findings": [{"level": f.level, "message": f.message} for f in result.findings],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
