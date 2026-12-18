"""Bound admission for synchronous callbacks used from asyncio."""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import BoundedSemaphore

from .errors import ErrorCode, failure

_WORKERS = 16
_POOL = ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="agmodelselect")
_SLOTS = BoundedSemaphore(_WORKERS)


async def run_sync[T](callback: Callable[[object], T], request: object) -> T:
    slots = _SLOTS
    if not slots.acquire(blocking=False):
        raise failure(ErrorCode.BUSY, "Synchronous model worker limit reached")
    context = copy_context()
    try:
        future = _POOL.submit(lambda: context.run(callback, request))
    except BaseException:
        slots.release()
        raise
    future.add_done_callback(lambda _: slots.release())
    return await asyncio.wrap_future(future)
