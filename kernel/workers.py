"""Bounded, serial ownership for synchronous resources used by async callers."""
from __future__ import annotations

import asyncio
import math
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor


def _validate_timeout(timeout: float | None, *, allow_none: bool = True) -> float | None:
    if timeout is None and allow_none:
        return None
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout < 0:
        raise ValueError('timeout must be a non-negative finite number')
    try:
        value = float(timeout)
    except OverflowError as error:
        raise ValueError('timeout must be a non-negative finite number') from error
    if not math.isfinite(value):
        raise ValueError('timeout must be a non-negative finite number')
    return value


class WorkerBusyError(RuntimeError):
    """The worker already owns its maximum number of outstanding jobs."""


class WorkerClosedError(RuntimeError):
    """The worker is shutting down and cannot accept another job."""


class WorkerShutdownError(TimeoutError):
    """Shutdown is still pending; calling close again will resume waiting."""


class BoundedWorker:
    """Run synchronous jobs serially, retaining ownership after cancellation.

    Capacity includes running and queued jobs. Cancellation can remove a queued
    job, but a running callable keeps its slot until it actually returns.
    """

    def __init__(self, name, capacity=16):
        if type(capacity) is not int or capacity < 1:
            raise ValueError('capacity must be a positive integer')
        self.name = name
        self.capacity = capacity
        self._lock = threading.RLock()
        self._executor = None
        self._jobs: set[Future] = set()
        self._closed = False
        self._shutdown_task = None

    def _get_executor(self):
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=self.name)
        return self._executor

    def _finished(self, job):
        with self._lock:
            self._jobs.discard(job)

    async def run(self, fn, *args, timeout: float | None = None, **kwargs):
        timeout = _validate_timeout(timeout, allow_none=True)
        with self._lock:
            if self._closed:
                raise WorkerClosedError(f'{self.name} is closed')
            if len(self._jobs) >= self.capacity:
                raise WorkerBusyError(f'{self.name} capacity ({self.capacity}) is full')
            # An idle executor can start the callable before cancellation is possible.
            if timeout == 0:
                raise TimeoutError(f'{self.name} job timed out after {timeout}s')
            job = self._get_executor().submit(fn, *args, **kwargs)
            self._jobs.add(job)
            job.add_done_callback(self._finished)
        deadline = None if timeout is None else time.monotonic() + timeout
        wrapped = asyncio.wrap_future(job)
        try:
            while not wrapped.done():
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        job.cancel()
                        if not wrapped.done():
                            wrapped.add_done_callback(
                                lambda fut: None if fut.cancelled() else fut.exception())
                        raise TimeoutError(f'{self.name} job timed out after {timeout}s')
                    wait_step = min(.05, remaining)
                else:
                    wait_step = .05
                try:
                    await asyncio.wait_for(asyncio.shield(wrapped), wait_step)
                except TimeoutError:
                    continue
            return wrapped.result()
        except asyncio.CancelledError:
            # Explicitly cancel now: wrap_future's cancellation propagation can
            # otherwise wait until the next event-loop callback is processed.
            job.cancel()
            if not wrapped.done():
                wrapped.add_done_callback(
                    lambda fut: None if fut.cancelled() else fut.exception())
            raise

    async def close(self, finalizer=None, timeout=5):
        """Stop accepting jobs and wait for cleanup without blocking the loop.

        Only the first close's finalizer is used. It runs on the owning thread
        after the current job; queued ordinary jobs are canceled. A timeout
        leaves shutdown owned by this instance, so a later close can await it.
        """
        timeout = _validate_timeout(timeout, allow_none=False)
        with self._lock:
            if self._shutdown_task is None:
                self._closed = True
                for job in tuple(self._jobs):
                    job.cancel()
                executor = self._executor
                if executor is None and finalizer is None:
                    return
                executor = self._get_executor()
                barrier = executor.submit(finalizer if finalizer is not None else lambda: None)
                # Reject submissions in the executor too, while allowing the
                # current job and the finalizer to complete in queue order.
                executor.shutdown(wait=False)

                def join():
                    executor.shutdown(wait=True)
                    return barrier.result()

                loop = asyncio.get_running_loop()
                done = loop.create_future()

                def finish_join():
                    try:
                        result = join()
                    except BaseException as error:  # noqa: BLE001  # Forward every worker-thread failure to its waiter.
                        try:
                            loop.call_soon_threadsafe(done.set_exception, error)
                        except RuntimeError:
                            pass
                    else:
                        try:
                            loop.call_soon_threadsafe(done.set_result, result)
                        except RuntimeError:
                            pass

                threading.Thread(target=finish_join, name=f'{self.name}-shutdown',
                                 daemon=True).start()
                self._shutdown_task = done
                # Retrieve eventual failures even if every waiting caller is
                # canceled or times out. Awaiting the task still raises them.
                self._shutdown_task.add_done_callback(
                    lambda task: None if task.cancelled() else task.exception())
            shutdown = self._shutdown_task
        try:
            deadline = time.monotonic() + timeout
            while not shutdown.done():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                try:
                    await asyncio.wait_for(asyncio.shield(shutdown), min(.05, remaining))
                except TimeoutError:
                    continue
            shutdown.result()
        except TimeoutError as error:
            # A finalizer can itself raise TimeoutError. Preserve that error
            # when shutdown finished, rather than describing it as pending.
            if shutdown.done():
                return shutdown.result()
            raise WorkerShutdownError(f'{self.name} shutdown is still pending') from error
