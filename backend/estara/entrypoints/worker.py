import asyncio
import signal

from .. import modules  # noqa: F401
from ..platform import db, jobs
from ..platform.app import setup_logging


async def main() -> None:
    setup_logging()
    task = asyncio.create_task(jobs.forever())
    for s in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(s, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    await db.close()


if __name__ == "__main__":
    asyncio.run(main())
