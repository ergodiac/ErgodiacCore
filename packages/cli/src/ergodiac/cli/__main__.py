"""Allow `python -m ergodiac.cli`."""

import sys

from ergodiac.cli import main

if __name__ == "__main__":
    sys.exit(main())
