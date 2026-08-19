"""Allow ``python -m iec62056``."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
