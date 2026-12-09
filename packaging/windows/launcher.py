"""Entry point for the Windows program (built by PyInstaller)."""

import sys

from webapp.desktop import main

if __name__ == "__main__":
    sys.exit(main())
