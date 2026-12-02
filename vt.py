"""Standalone entry point; bin/vt.cmd preserves the caller's working directory."""
from video_tools.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
