"""Adaptive difficulty: keep the training task where the model succeeds sometimes.

A ``Curriculum`` walks one env parameter through ordered ``levels`` (easy -> hard). After each batch
it records the success rate; when the recent rate rises above ``band[1]`` it moves one level harder,
below ``band[0]`` one level easier. Pass rates near 0 or 1 carry little learning signal, so this keeps
training inside the useful band (the idea behind adaptive-difficulty environments such as RLVE / VICO,
implemented here independently and simply).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Sequence


@dataclass
class Curriculum:
    param: str
    levels: Sequence[Any]
    base: dict = field(default_factory=dict)
    band: tuple[float, float] = (0.4, 0.8)
    window: int = 5
    start: int = 0

    def __post_init__(self):
        self.level = self.start
        self._recent: deque[float] = deque(maxlen=self.window)
        self.history: list[tuple[int, float]] = []

    def kwargs(self) -> dict:
        return {**self.base, self.param: self.levels[self.level]}

    def update(self, success_rate: float) -> int:
        """Record a batch's success rate; returns the (possibly new) level index."""
        self._recent.append(success_rate)
        self.history.append((self.level, success_rate))
        if len(self._recent) == self.window:
            mean = sum(self._recent) / len(self._recent)
            if mean > self.band[1] and self.level < len(self.levels) - 1:
                self.level += 1
                self._recent.clear()
            elif mean < self.band[0] and self.level > 0:
                self.level -= 1
                self._recent.clear()
        return self.level
