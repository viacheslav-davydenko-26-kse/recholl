"""One server at a time on a data folder, and no import while it runs."""

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Busy(Exception):
    """Another process holds the data folder."""


@contextmanager
def data_lock(folder: Path) -> Iterator[None]:
    """Held until the block ends; the system frees it when the process dies. It also works
    between containers that share the volume."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "server.lock", "w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy(f"a Recholl server or an import is using {folder}: stop it first") from None
        yield
