import pytest

from app.storage.streaming import iter_file_chunks


class _FakeHandle:
    def __init__(self, chunks: list[bytes], *, error_after_first: bool = False) -> None:
        self._chunks = list(chunks)
        self._error_after_first = error_after_first
        self.closed = False

    def read(self, _size: int) -> bytes:
        if self._error_after_first and not self._chunks:
            raise OSError("read failed")
        return self._chunks.pop(0) if self._chunks else b""

    def close(self) -> None:
        self.closed = True


def test_stream_closes_handle_after_normal_completion() -> None:
    handle = _FakeHandle([b"a", b"b"])
    assert b"".join(iter_file_chunks(handle)) == b"ab"
    assert handle.closed is True


def test_stream_closes_handle_when_client_disconnects() -> None:
    handle = _FakeHandle([b"a", b"b"])
    iterator = iter_file_chunks(handle)
    assert next(iterator) == b"a"
    iterator.close()
    assert handle.closed is True


def test_stream_closes_handle_when_read_fails() -> None:
    handle = _FakeHandle([b"a"], error_after_first=True)
    iterator = iter_file_chunks(handle)
    assert next(iterator) == b"a"
    with pytest.raises(OSError, match="read failed"):
        next(iterator)
    assert handle.closed is True
