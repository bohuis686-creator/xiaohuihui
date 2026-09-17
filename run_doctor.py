"""Source and PyInstaller entry point."""
import sys

if sys.version_info < (3, 11):
    raise SystemExit("Agent Connection Doctor requires Python 3.11 or newer.")

from agent_doctor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
