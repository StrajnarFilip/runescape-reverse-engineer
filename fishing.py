"""Travel by Fishing level and drop matching fish. Use --check to inspect or --local to stay."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "python"))
    from rs3_reader.fishing import main

    main(sys.argv[1:], run=True, description=__doc__)
