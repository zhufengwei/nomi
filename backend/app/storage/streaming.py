from collections.abc import Iterator
from typing import BinaryIO


def iter_file_chunks(file_obj: BinaryIO, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    """Stream a private file and always close its handle.

    Used by download endpoints instead of handing a raw file object to
    StreamingResponse, which never closes it. The finally block also runs when
    the client disconnects and Starlette closes the iterator.
    """
    try:
        while chunk := file_obj.read(chunk_size):
            yield chunk
    finally:
        file_obj.close()
