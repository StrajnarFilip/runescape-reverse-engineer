"""Skip Tutorial Island and unlock the default lodestones without opening the picker."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "python"))
    from rs3_reader.tutorial import main

    sys.exit(main())
