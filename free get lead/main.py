"""LeadForge entry point."""

import sys


def main() -> int:
    try:
        from leadforge.ui.app import run
    except ImportError as exc:
        print(f"LeadForge could not start: {exc}", file=sys.stderr)
        print("Install the requirements with:  pip install -r requirements.txt", file=sys.stderr)
        return 1

    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
