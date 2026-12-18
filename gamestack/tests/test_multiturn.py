import numpy as np
import pytest
from gymnasium import spaces

torch = pytest.importorskip("torch")

from gamestack.core import GameEnv
from gamestack.rl.models import BagOfWords
from gamestack.rl.multiturn import MultiTurnConfig, lambda_returns, multiturn_step
from gamestack.rl.rollout import collect


class DelayedCode(GameEnv):
    """Each step shows a symbol; the right action is that symbol's index. The reward (+1 only if every
    step was right) arrives at the very end, so the policy must learn from delayed credit."""

    name = "delayed_code"

    def __init__(self, length=4, k=3):
        super().__init__()
        self.length, self.k = length, k
        self.action_space = spaces.Discrete(k)
        self.observation_space = spaces.Box(0, k, (1,), np.int64)

    def reset(self, *, seed=None, options=None):
        self._reset_rng(seed)
        self.code = self.np_random.integers(0, self.k, size=self.length)
        self.t, self.ok = 0, True
        return self._observation(), {}

    def _observation(self):
        return np.array([self.code[min(self.t, self.length - 1)]])

    def step(self, a):
        self.ok &= int(a) == int(self.code[self.t])
        self.t += 1
        done = self.t >= self.length
        return self._observation(), (1.0 if (done and self.ok) else 0.0), done, False, {}

    def legal_actions(self):
        return list(range(self.k))

    def action_name(self, a):
        return f"press{a}"

    def text_observation(self):
        return f"Text: want{self.code[min(self.t, self.length - 1)]}"

    def action_prompt(self):
        return "Press the wanted key."


def test_lambda_returns():
    assert lambda_returns([0, 0, 1]) == [1, 1, 1]
    assert lambda_returns([0, 0, 1], gamma=0.5) == [0.25, 0.5, 1]
    # lambda = 0 bootstraps fully from the value of the next state
    assert lambda_returns([0, 0, 1], values=[9, 2, 3], lam=0.0) == [2, 3, 1]
    with pytest.raises(ValueError):
        lambda_returns([1], lam=0.5)


def test_multiturn_learns_from_delayed_reward():
    torch.manual_seed(0)
    m = BagOfWords(3)
    opt = torch.optim.Adam(m.parameters(), lr=0.1)
    env_fn = lambda: DelayedCode()  # noqa: E731
    first = None
    for s in range(60):
        out = multiturn_step(m, opt, env_fn, range(s * 8, s * 8 + 8), MultiTurnConfig(group_size=8))
        first = first if first is not None else out["mean_return"]
    eps = collect(env_fn, m, list(range(10_000, 10_200)), greedy=True)
    solved = sum(e.ret > 0 for e in eps) / len(eps)
    assert first < 0.1 and solved > 0.9, (first, solved)


def test_multiturn_runs_on_a_registered_active_env():
    from gamestack import make

    m = BagOfWords(10)
    opt = torch.optim.Adam(m.parameters(), lr=0.01)
    out = multiturn_step(m, opt, lambda: make("pointer_chase", n=5, hops=1), range(4), MultiTurnConfig(group_size=4, max_steps=20))
    assert out["mean_len"] >= 1
