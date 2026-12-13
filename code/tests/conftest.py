"""Shared fixtures. Tests never call the network (respx mocks httpx) and never write inside dataset/."""
from __future__ import annotations

import asyncio
import csv
from pathlib import Path

import pytest

from agent.routing import Routing, load_routing
from config.settings import CODE_DIR, REPO_ROOT, Settings

DATASET = REPO_ROOT / "dataset"
FAKE_KEY = "gsk_" + "T3stKeyNotReal" * 4


class FakeClock:
    """Deterministic monotonic clock whose async sleep advances time instantly."""

    def __init__(self, start: float = 1_000.0) -> None:
        self.t = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s

    async def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += max(0.0, s)
        await asyncio.sleep(0)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("GROQ_API_KEY", "ORCH_GROQ_API_KEY", "ORCH_PER_MODEL_CONCURRENCY", "ORCH_GLOBAL_CONCURRENCY"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(_env_file=None, runs_dir=tmp_path / "runs")


@pytest.fixture(scope="session")
def routing() -> Routing:
    return load_routing(CODE_DIR / "config" / "models.yaml")


def read_dataset_csv(name: str) -> list[dict[str, str]]:
    with (DATASET / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))
