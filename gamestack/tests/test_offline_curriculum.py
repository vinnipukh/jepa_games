import pytest

torch = pytest.importorskip("torch")

from gamestack import make
from gamestack.rl.calibration import ece, nll, predict_probs
from gamestack.rl.calibrate import random_policy
from gamestack.rl.curriculum import Curriculum
from gamestack.rl.models import BagOfWords
from gamestack.rl.offline import log_decisions, offline_step
from gamestack.rl.supervised import ce_step

KW = dict(task="topic", n_classes=4, noise=0.35)


def test_offline_learning_from_random_logs_is_accurate_and_calibrated():
    """Only right/wrong feedback on a random policy's choices; never the true label of a miss."""
    torch.manual_seed(0)
    env_fn = lambda: make("classify", **KW)  # noqa: E731
    logs = log_decisions(env_fn, random_policy(4), range(6000))
    assert 0.15 < sum(r.outcome for r in logs) / len(logs) < 0.35
    m = BagOfWords(4)
    opt = torch.optim.Adam(m.parameters(), lr=0.05)
    for epoch in range(3):
        for i in range(0, len(logs), 64):
            offline_step(m, opt, logs[i:i + 64])
    logits, y = predict_probs(m, env_fn, range(90_000, 90_400))
    p = torch.softmax(logits, -1)
    assert (p.argmax(-1) == y).float().mean() > 0.85
    assert ece(p, y) < 0.1 and nll(p, y) < 0.5


def test_propensity_weights_are_bounded():
    from gamestack.rl.offline import Record

    m = BagOfWords(4)
    opt = torch.optim.Adam(m.parameters(), lr=0.01)
    recs = [Record("Text: a b", [0, 1, 2, 3], 0, 1.0, 1e-9), Record("Text: c", [0, 1, 2, 3], 1, 0.0, 0.5)]
    out = offline_step(m, opt, recs)
    assert out["loss"] == out["loss"]


def test_curriculum_moves_up_and_down():
    c = Curriculum("noise", [0.0, 0.2, 0.4, 0.6], base={"task": "topic"}, band=(0.4, 0.8), window=2)
    assert c.kwargs() == {"task": "topic", "noise": 0.0}
    c.update(0.9); c.update(0.95)
    assert c.level == 1
    c.update(0.1); c.update(0.2)
    assert c.level == 0
    c.update(0.1); c.update(0.1)
    assert c.level == 0  # never below the easiest level


def test_curriculum_drives_training_to_harder_levels():
    torch.manual_seed(0)
    c = Curriculum("noise", [0.0, 0.2, 0.4, 0.55], base=dict(task="topic", n_classes=4), band=(0.3, 0.85), window=3)
    m = BagOfWords(4)
    opt = torch.optim.Adam(m.parameters(), lr=0.05)
    for s in range(80):
        stats = ce_step(m, opt, lambda: make("classify", **c.kwargs()), range(s * 32, s * 32 + 32))
        c.update(stats["accuracy"])
    assert c.level >= 2, c.history[-5:]


def test_compose_splits_are_disjoint():
    for split, want_held in (("train", False), ("test", True)):
        env = make("classify", task="compose", split=split, held_out=(0, 1))
        for s in range(300):
            env.reset(seed=s)
            held = env.text.endswith("ask: segB") and env.label in (0, 1)
            assert held == want_held
    env = make("classify", task="compose")
    env.reset(seed=0)
    assert "segA:" in env.text and "segB:" in env.text
