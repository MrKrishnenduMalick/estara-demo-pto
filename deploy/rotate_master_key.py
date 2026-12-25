"""After putting a new key first in MASTER_KEYS (new,old) and redeploying, run this once from backend/:
    python ../deploy/rotate_master_key.py
Then remove the old key. No provider key is ever printed."""
import asyncio
import sys

sys.path.insert(0, ".")
from estara.platform import db, security


async def main() -> None:
    async with db.tx() as t:
        ids = [r["id"] for r in await t.all("select id from app_all_workspaces() id")]
    for i in ids:
        async with db.tx(i) as t:
            await security.rewrap(t)
    await db.close()
    print(f"{len(ids)} workspace(s) now use the new key. The old one can be removed from MASTER_KEYS.")

asyncio.run(main())
