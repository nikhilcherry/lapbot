"""`python -m lapbot` — what the service files call."""

import sys

from .agent import main

if __name__ == "__main__":
    sys.exit(main())
