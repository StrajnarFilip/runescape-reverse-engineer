"""Open the RS3 lodestone picker, or use --cli for an unattended run."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "python"))
    from rs3_reader.lodestone_unlocker import main

    sys.exit(main())
