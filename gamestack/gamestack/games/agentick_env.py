"""Agentick (github.com/roger-creus/agentick, MIT): 37 grid-world tasks for RL / LLM / VLM agents.

Wraps ``agentick.make(task, difficulty=..., render_mode="language", reward_mode=...)`` into a
``GameEnv``: the language rendering is the text observation, ``get_valid_actions()`` (a mask) gives
the legal actions and ``action_space_obj.get_action_name(i)`` their names. Written from the repo's
source (``agentick/core/env.py``, ``agentick/tasks/registry.py``); install with
``pip install "agentick @ git+https://github.com/roger-creus/agentick"`` (Python >= 3.11).
"""

from __future__ import annotations

import numpy as np
from gymnasium import spaces

from gamestack.core import GameEnv


class AnyText(spaces.Text):
    """A Text space that accepts any string up to ``max_length``. Agentick's language observations
    contain characters outside the charset its own ``Text`` space declares (e.g. "5×5 room"), so its
    observations fail its own ``observation_space.contains`` (found when the real package was first
    tested here)."""

    def contains(self, x) -> bool:
        return isinstance(x, str) and self.min_length <= len(x) <= self.max_length


class AgentickGame(GameEnv):
    name = "agentick"

    def __init__(self, task: str = "GoToGoal-v0", difficulty: str = "easy", reward_mode: str = "sparse", **kwargs):
        super().__init__()
        import agentick  # optional dependency

        self.task = task
        self.env = agentick.make(task, difficulty=difficulty, render_mode="language", reward_mode=reward_mode, **kwargs)
        self.action_space = self.env.action_space
        inner = self.env.observation_space
        self.observation_space = (AnyText(max_length=inner.max_length, min_length=inner.min_length)
                                  if isinstance(inner, spaces.Text) else inner)
        self._last = None
        self._done = False

    def reset(self, *, seed=None, options=None):
        self._illegal_count = 0
        self._last, info = self.env.reset(seed=seed, options=options)
        self._done = False
        return self._last, info

    def _observation(self):
        return self._last

    def step(self, action):
        a = int(action)
        if self._done or a not in self.legal_actions():
            return self._illegal()
        self._last, r, term, trunc, info = self.env.step(a)
        self._done = bool(term or trunc)
        return self._last, float(r), bool(term), bool(trunc), info

    def legal_actions(self):
        mask = np.asarray(self.env.get_valid_actions())
        return [int(i) for i in np.flatnonzero(mask)]

    def action_name(self, action):
        return str(self.env.action_space_obj.get_action_name(int(action))).lower().replace(" ", "_")

    def text_observation(self):
        return str(self.env.get_text_observation())

    def action_prompt(self):
        return (f"Agentick task {self.task}. Reach the task's goal in the grid world. "
                "Reply with exactly one action name: " + ", ".join(self.action_names().values()) + ".")
