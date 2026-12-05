"""Run: .venv\\Scripts\\python -m pytest tests  (or just python tests\\test_scout_parse.py)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper.scout import parse_card, rank  # noqa: E402

CASES = [
    (["Reach", "×", "with", " Mindful Agency", "$20,000+ Social Media Justice Clipping Campaign", "$5.9K", "/$20.8K", "40", "$3/1K"],
     {"name": "$20,000+ Social Media Justice Clipping Campaign", "paid": 5900, "budget": 20800, "creators": 40, "cpm": 3}),
    (["The Clip Ship", "·", "1w", "Mumford & Sons", "$2.7K", "/$12.4K", "56", "$2/1K"],
     {"name": "Mumford & Sons", "org": "The Clip Ship", "age": "1w", "budget": 12400, "creators": 56, "cpm": 2}),
    (["Reach", "·", "1w", "$30,000 LACY CLIPPING CAMPAIGN", "1.5K", "⁦$30K⁩ pool"],
     {"name": "$30,000 LACY CLIPPING CAMPAIGN", "creators": 1500, "budget": 30000, "payout_type": "pool"}),
    (["Clipping Culture", "·", "1w", "L3VEL3 - Hair", "$1K", "/$10.1K", "54",
      "Up to $2.00 per 1K views, by viewer country", "Up to $2.00/1K"],
     {"name": "L3VEL3 - Hair", "budget": 10100, "creators": 54, "cpm": 2}),
    (["Motion Clipping", "·", "2mo", "Tradever Prop Firm| $2k Budget", "$993", "/$2K", "395", "⁦$1–$3⁩/1K"],
     {"name": "Tradever Prop Firm| $2k Budget", "age": "2mo", "creators": 395, "cpm": 3, "cpm_min": 1}),
]


def test_parse():
    for lines, want in CASES:
        got = parse_card("/c/campaigns/00000000-0000-0000-0000-000000000000", lines)
        for k, v in want.items():
            assert got.get(k) == v, (k, got.get(k), v, lines)


def test_rank():
    camps = [parse_card("/c/campaigns/x%d" % i, l) for i, (l, _) in enumerate(CASES)]
    out = rank(camps)
    assert all(0 <= c["score"] <= 100 for c in out)
    assert out == sorted(out, key=lambda c: c["score"], reverse=True)


if __name__ == "__main__":
    test_parse()
    test_rank()
    print("ok")
