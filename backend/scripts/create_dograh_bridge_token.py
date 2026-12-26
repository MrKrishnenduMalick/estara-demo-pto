"""Issue a short-lived workspace-scoped Dograh bridge token.

Run from backend/: python scripts/create_dograh_bridge_token.py <workspace-uuid>
Set DOGRAH_BRIDGE_SECRET to the same 32+ character secret used by the API.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from estara.realestate.dograh_bridge import issue_token


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace_id", help="ESTARA workspace UUID")
    parser.add_argument("--hours", type=int, default=24, choices=range(1, 169), metavar="1..168")
    args = parser.parse_args()
    print(issue_token(args.workspace_id, int(time.time()) + args.hours * 3600))


if __name__ == "__main__":
    main()
