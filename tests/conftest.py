"""Optional CI sharding: PYTEST_SHARD="<k>/<n>" (k is 1-based) keeps every
n-th collected test, starting at the k-th, after marker deselection. The n
shards are disjoint and together run the whole selected suite. Unset, it
does nothing."""

from __future__ import annotations

import os

import functools
import tempfile

# Parts installed on this machine must not change what the tests see.
os.environ["REDACTOR_PARTS_DIR"] = os.path.join(tempfile.mkdtemp(prefix="blackbar-parts-"), "parts")

import pytest
from starlette.testclient import TestClient

# The server refuses hostnames that are not local, so API tests call it the
# way a browser on this machine does instead of as Starlette's "testserver".
TestClient.__init__ = functools.partialmethod(  # type: ignore[method-assign]
    TestClient.__init__, base_url="http://127.0.0.1:8000"
)


def parse_shard(value: str) -> tuple[int, int]:
    k, _, n = value.partition("/")
    index, total = int(k), int(n)
    if not 1 <= index <= total:
        raise ValueError(f"PYTEST_SHARD must be k/n with 1 <= k <= n, got {value!r}")
    return index, total


def shard_split(items: list, index: int, total: int) -> tuple[list, list]:
    """(kept, deselected): round-robin by collection order."""
    kept = [item for i, item in enumerate(items) if i % total == index - 1]
    dropped = [item for i, item in enumerate(items) if i % total != index - 1]
    return kept, dropped


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    value = os.environ.get("PYTEST_SHARD", "").strip()
    if not value:
        return
    index, total = parse_shard(value)
    kept, dropped = shard_split(list(items), index, total)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept
