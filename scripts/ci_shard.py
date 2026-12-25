"""Print the test files that belong to one CI shard.

Usage: python scripts/ci_shard.py INDEX TOTAL   (INDEX counts from 1)

CI splits the suite over several runners. Every test file goes to exactly one
shard. Files are placed heaviest first on the lightest shard, so shards finish
at about the same time. The weights are rough CI seconds from
.github/test-weights.json; a file with no entry counts as one second. A stale
weight only makes the split less even, it can never drop a file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = ROOT / ".github" / "test-weights.json"
PATTERNS = ("tests/test_*.py", "packages/*/tests/test_*.py")


def split(files: list[str], weights: dict[str, float], total: int) -> list[list[str]]:
    shards: list[tuple[float, list[str]]] = [(0.0, []) for _ in range(total)]
    for name in sorted(files, key=lambda f: (-weights.get(f, 1.0), f)):
        lightest = min(range(total), key=lambda i: (shards[i][0], i))
        load, members = shards[lightest]
        shards[lightest] = (load + weights.get(name, 1.0), [*members, name])
    return [sorted(members) for _, members in shards]


def main(argv: list[str]) -> int:
    index, total = int(argv[0]), int(argv[1])
    if not 1 <= index <= total:
        raise SystemExit(f"shard {index} is not between 1 and {total}")
    files = [p.relative_to(ROOT).as_posix() for g in PATTERNS for p in ROOT.glob(g)]
    weights = json.loads(WEIGHTS.read_text(encoding="utf-8"))
    print("\n".join(split(files, weights, total)[index - 1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
