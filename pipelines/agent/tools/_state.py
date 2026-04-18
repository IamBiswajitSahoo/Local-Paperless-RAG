"""Read-state tracking for staleness guards on Edit/Write tools."""

from dataclasses import dataclass, field


@dataclass
class ReadEntry:
    mtime: float
    offset: int | None = None
    limit: int | None = None


class ReadState:
    """Tracks which files have been Read and their mtime at read time.

    Edit and Write tools consult this to reject stale writes.
    Designed to live on the LangGraph agent state so it persists across tool calls.
    """

    _entries: dict[str, ReadEntry] = field(default_factory=dict)

    def __init__(self) -> None:
        self._entries: dict[str, ReadEntry] = {}

    def record(self, path: str, mtime: float, offset: int | None = None, limit: int | None = None) -> None:
        self._entries[path] = ReadEntry(mtime=mtime, offset=offset, limit=limit)

    def get(self, path: str) -> ReadEntry | None:
        return self._entries.get(path)

    def was_read(self, path: str) -> bool:
        return path in self._entries

    def clear(self, path: str) -> None:
        self._entries.pop(path, None)
