"""Start the Divination trainer with foreground input. F12 stops it."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "python"))
    from rs3_reader.divination import main

    main(["--run", *sys.argv[1:]], description=__doc__)
