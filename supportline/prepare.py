"""Prepare every call of a run: python -m supportline.prepare RUN SCENARIOS.json ARM [ids...]"""

import json
import sys
from pathlib import Path

from .sim import prepare


def main() -> None:
    run, path, arm, *ids = sys.argv[1:]
    scenarios = json.loads(Path(path).read_text())
    for sc in scenarios:
        if ids and sc["id"] not in ids:
            continue
        d = prepare(run, sc, arm)
        print(d)


if __name__ == "__main__":
    main()
