"""Entry point:  python3 -I run.py --root <state root> --home <home> <tick|status|set-mode|record-intervention>

`python3 -I` removes the working directory and the script directory from sys.path, so this file adds its own directory (the release) explicitly. Nothing else happens here."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from promotionlab.cli import main  # noqa: E402

sys.exit(main())
