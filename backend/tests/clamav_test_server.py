"""Loopback fake clamd speaking the zINSTREAM protocol for scanner tests."""

from __future__ import annotations

import socket
import struct
import threading
import time


class FakeClamdServer:
    def __init__(
        self,
        response: bytes | None = b"stream: OK\x00",
        *,
        delay: float = 0.0,
    ) -> None:
        self.response = response
        self.delay = delay
        self.payloads: list[bytes] = []
        self.commands: list[bytes] = []
        self.errors: list[Exception] = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self._sock.settimeout(0.1)
        self.port = int(self._sock.getsockname()[1])
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @staticmethod
    def _read_exact(connection: socket.socket, size: int) -> bytes:
        data = b""
        while len(data) < size:
            part = connection.recv(size - len(data))
            if not part:
                raise ConnectionError("client closed connection before completing stream")
            data += part
        return data

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                connection, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with connection:
                connection.settimeout(3)
                try:
                    command_bytes = bytearray()
                    while True:
                        byte = connection.recv(1)
                        if not byte:
                            raise ConnectionError("client closed before command terminator")
                        command_bytes.extend(byte)
                        if byte == b"\x00":
                            break
                    self.commands.append(bytes(command_bytes))
                    chunks: list[bytes] = []
                    while True:
                        length = struct.unpack(">I", self._read_exact(connection, 4))[0]
                        if length == 0:
                            break
                        chunks.append(self._read_exact(connection, length))
                    self.payloads.append(b"".join(chunks))
                    if self.delay:
                        time.sleep(self.delay)
                    if self.response is not None:
                        connection.sendall(self.response)
                except OSError as exc:
                    if not self._stop.is_set():
                        self.errors.append(exc)
                except Exception as exc:  # noqa: BLE001 - captured for test assertions
                    self.errors.append(exc)

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2)
