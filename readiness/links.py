"""Loopback TCP links with independent queues in each direction."""

import asyncio
from contextlib import contextmanager
from concurrent.futures import Future
import os
import random
import threading
import time


async def forward(reader, writer, latency_ms, jitter_ms, mbps, seed, stats, capture=None):
    queue = asyncio.Queue(maxsize=256)
    loop = asyncio.get_running_loop()
    rng = random.Random(seed)

    async def enqueue():
        available = arrival = loop.time()
        while payload := await reader.read(16384):
            if not stats["bytes"] and "firstReadNs" not in stats:
                stats["firstReadNs"] = time.time_ns()
            # Serialization and propagation can overlap. Charging a full
            # one-way delay per socket read would artificially throttle TCP.
            available = max(available, loop.time()) + 8 * len(payload) / (mbps * 1e6)
            delay = max(0, rng.gauss(latency_ms, jitter_ms)) / 1000
            arrival = max(arrival, available + delay)
            await queue.put((arrival, payload))
        await queue.put(None)

    async def send():
        while item := await queue.get():
            when, payload = item
            await asyncio.sleep(max(0, when - loop.time()))
            if capture is not None:
                capture.append((time.time_ns(), payload))
            writer.write(payload)
            await writer.drain()
            stats["bytes"] += len(payload)
            stats["writes"] += 1
            stats["maxLateMs"] = max(stats["maxLateMs"], 1000 * (loop.time() - when))
        if writer.can_write_eof():
            writer.write_eof()

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(enqueue())
        tasks.create_task(send())


@contextmanager
def link(target, rtt_ms, jitter_ms, mbps=100, *, cpus=None, capture=None):
    """Run an isolated bidirectional link until both endpoints have shut down."""
    if min(target, rtt_ms, mbps) <= 0 or jitter_ms < 0:
        raise ValueError("invalid link")
    ready = Future()
    stats = dict(
        targetRttMs=rtt_ms,
        oneWayJitterMs=jitter_ms,
        mbps=mbps,
        bytes=0,
        writes=0,
        maxLateMs=0.0,
    )
    errors = []
    connections = set()

    async def connect(reader, writer):
        handler = asyncio.current_task()
        connections.add(handler)
        writers = [writer]
        try:
            peer, out = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", target), 5)
            writers.append(out)
            async with asyncio.TaskGroup() as tasks:
                for i, (src, dst) in enumerate(((reader, out), (peer, writer))):
                    tasks.create_task(
                        forward(
                            src,
                            dst,
                            rtt_ms / 2,
                            jitter_ms,
                            mbps,
                            i + int(rtt_ms),
                            stats,
                            capture[i] if capture is not None else None,
                        )
                    )
        except* (ConnectionError, BrokenPipeError):
            pass
        except* Exception as exc:
            errors.append(exc)
        finally:
            connections.discard(handler)
            for stream in writers:
                stream.close()

    async def serve():
        server = await asyncio.start_server(connect, "127.0.0.1", 0)
        stop = asyncio.Event()
        async with server:
            ready.set_result((server.sockets[0].getsockname()[1], asyncio.get_running_loop(), stop))
            await stop.wait()
            # A partition can end the link while both nodes are still running.
            # Server.wait_closed() may wait for these clients to disconnect.
            server.close()
            clients = list(connections)
            for handler in clients:
                handler.cancel()
            await asyncio.gather(*clients, return_exceptions=True)

    def run():
        try:
            if cpus is not None:
                os.sched_setaffinity(0, cpus)
                stats["cpus"] = sorted(os.sched_getaffinity(0))
                if stats["cpus"] != list(cpus):
                    raise ValueError("unexpected proxy affinity")
            asyncio.run(serve())
        except Exception as exc:
            if not ready.done():
                ready.set_exception(exc)
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    port, loop, stop = ready.result(timeout=10)
    try:
        yield port, stats
    finally:
        loop.call_soon_threadsafe(stop.set)
        thread.join(10)
        if thread.is_alive():
            raise TimeoutError("link shutdown")
        if errors:
            raise errors[0]
