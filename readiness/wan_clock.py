"""Estimate inter-host clock offsets over the pilot's private TCP paths."""

from contextlib import contextmanager
import socket
import socketserver
from statistics import median
from threading import Thread
import time

CLOCK_PORT = 24200


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(10)
        while self.request.recv(1):
            self.request.sendall(time.time_ns().to_bytes(8, "big"))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


@contextmanager
def server(index):
    with Server(("127.0.0.1", CLOCK_PORT + index), Echo) as listener:
        thread = Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            listener.shutdown()
            thread.join(5)


def probe(index, count=9):
    # The midpoint is an estimate. Asymmetric delay can shift it by as much
    # as half the round trip even when both clocks run at the same rate.
    data = []
    with socket.create_connection(("127.0.0.1", CLOCK_PORT + index), timeout=8) as conn:
        with conn.makefile("rb") as reader:
            for _ in range(count):
                start = time.time_ns()
                conn.sendall(b"t")
                raw = reader.read(8)
                end = time.time_ns()
                if len(raw) != 8 or end < start:
                    raise ValueError("invalid clock observation")
                peer = int.from_bytes(raw, "big")
                data.append(((end - start) / 1000, (peer - (start + end) // 2) / 1000))
    best, offset = min(data)
    return dict(minRttUs=best, offsetUs=offset, medianRttUs=median(r for r, _ in data))
