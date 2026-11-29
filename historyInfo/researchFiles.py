"""Read hotel research from its local catalog, including owner corrections."""

from contextlib import contextmanager
from contextvars import ContextVar
import csv
from io import StringIO
from pathlib import Path


_snapshot = ContextVar("hotel_research_snapshot", default=None)


@contextmanager
def researchSnapshot(directory, snapshot, asOf=None):
    """Use a consistent SQLite copy and correction date while producers rebuild derived data."""
    token = _snapshot.set((Path(directory).resolve(), Path(snapshot), asOf))
    try:
        yield
    finally:
        _snapshot.reset(token)


def catalogLocation(path):
    setting = _snapshot.get()
    if setting and setting[0] == path.parent.resolve():
        return setting[1], setting[2]
    return path.parent, None


def hasResearchCsv(path):
    from historyInfo.hotelCatalog import hasCatalogDataset

    path = Path(path)
    return path.is_file() or hasCatalogDataset(catalogLocation(path)[0], path.name)


def researchVersion(path):
    """Key parsed-data caches on both source refreshes and saved database revisions."""
    from historyInfo.hotelCatalog import readCatalogVersion

    path = Path(path)
    directory, asOf = catalogLocation(path)
    version = readCatalogVersion(directory, path.name, asOf=asOf)
    if version is not None:
        return version
    if path.is_file():
        stat = path.stat()
        return stat.st_mtime_ns, stat.st_size
    return None


def openResearchCsv(path):
    """Expose the same CSV interface to the existing importers and their validators."""
    from historyInfo.hotelCatalog import readCatalogDataset

    path = Path(path)
    directory, asOf = catalogLocation(path)
    dataset = readCatalogDataset(directory, path.name, asOf=asOf)
    if dataset is None:
        return path.open(encoding="utf-8-sig", newline="")
    headers, rows = dataset
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=headers)
    writer.writeheader()
    writer.writerows(rows)
    stream.seek(0)
    return stream
