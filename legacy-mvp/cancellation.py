"""Propagate cancellation across asyncio.to_thread boundaries."""
import asyncio
from contextvars import ContextVar
stop_event = ContextVar("stop_event",default=None)


def check():
    signal = stop_event.get()
    if signal is not None and signal.is_set():
        raise asyncio.CancelledError()
