import pytest

torch = pytest.importorskip("torch")

from gamestack.rl.compare import CompareConfig, compare, to_markdown
from gamestack.rl.models import BagOfWords
from gamestack.rl.supervised import ce_step
from gamestack import make


def test_supervised_baseline_learns():
    torch.manual_seed(0)
    kw = dict(task="topic", n_classes=4, noise=0.35)
    m = BagOfWords(4)
    opt = torch.optim.Adam(m.parameters(), lr=0.05)
    for s in range(60):
        stats = ce_step(m, opt, lambda: make("classify", **kw), range(s * 16, s * 16 + 16))
    assert stats["accuracy"] > 0.85


def test_compare_table_and_expected_ordering():
    rows = compare("classify", dict(task="topic", n_classes=4, noise=0.35), BagOfWords,
                   CompareConfig(steps=80, n_cal=200, n_test=300))
    by = {r["method"]: r for r in rows}
    assert set(by) == {"untrained", "untrained + temperature", "supervised", "supervised + temperature",
                       "rlcd", "rlcd + temperature"}
    # Both trained methods beat the untrained model on every proper score.
    for m in ("supervised", "rlcd"):
        assert by[m]["accuracy"] > by["untrained"]["accuracy"] + 0.3
        assert by[m]["brier"] < by["untrained"]["brier"] and by[m]["nll"] < by["untrained"]["nll"]
    # Temperature never makes NLL on held-out data much worse.
    for m in ("supervised", "rlcd"):
        assert by[f"{m} + temperature"]["nll"] <= by[m]["nll"] + 0.05
    md = to_markdown(rows, "t")
    assert md.count("\n|") == 8


def test_rlcd_does_not_become_overconfident_on_unlearnable_task():
    """Regression: with std-normalised advantages RLCD reached NLL 1.31 on parity (honest = ln 2 = 0.693)
    for an order-blind model; with the mean baseline it stays near ln 2."""
    rows = compare("classify", dict(task="parity", n_words=8), BagOfWords,
                   CompareConfig(steps=80, n_cal=200, n_test=300, methods=("rlcd",)))
    assert rows[0]["nll"] < 0.8, rows[0]
