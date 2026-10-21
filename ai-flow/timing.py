"""Wall-clock phase accounting for an ai-flow agent invocation."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

PHASES = ("analysis", "code", "build", "tests", "fixes", "docs", "unclassified")
MARKER = re.compile(r"^AI_FLOW_PHASE: (analysis|code|build|tests|fixes|docs)$")


@dataclass
class RunTiming:
    seconds: dict[str, float] = field(default_factory=dict)
    phase: str = "unclassified"
    started: float = field(default_factory=time.perf_counter)
    last: float = field(init=False)

    def __post_init__(self) -> None:
        self.last = self.started

    def observe(self, line: str) -> None:
        match = MARKER.fullmatch(line.strip())
        if match:
            self.switch(match.group(1))

    def switch(self, phase: str) -> None:
        now = time.perf_counter()
        self.seconds[self.phase] = self.seconds.get(self.phase, 0.0) + now - self.last
        self.phase, self.last = phase, now

    def finish(self) -> None:
        self.switch("unclassified")


def ascii_chart(seconds: dict[str, float]) -> str:
    labels = {
        "analysis": "Анализ", "code": "Написание кода", "build": "Сборка",
        "tests": "Проверки и тесты", "fixes": "Исправления", "docs": "Документация",
        "unclassified": "Без детализации", "runner": "Runner/сервисы",
    }
    total = sum(seconds.values())
    scale = max(seconds.values(), default=0.0)
    rows = []
    for key in (*PHASES, "runner"):
        value = seconds.get(key, 0.0)
        if value <= 0:
            continue
        width = max(1, round(value / scale * 24)) if scale else 0
        rows.append(f"  {labels[key]:<21} | {'#' * width:<24} | {value / 60:7.1f} мин")
    rows.append(f"  {'Всего':<21} | {'':24} | {total / 60:7.1f} мин")
    return "\n".join(rows)
