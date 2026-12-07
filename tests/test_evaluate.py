import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from evaluate import is_correct  # noqa: E402


def test_a_total_label_with_one_decimal_place_is_matched():
    # SROIE receipt 474 is labelled "43.7"; the receipt prints 43.70.
    assert is_correct("total", "43.70", {"total": "43.7"})


def test_a_wrong_total_is_still_wrong():
    assert not is_correct("total", "43.70", {"total": "43.07"})
    assert not is_correct("total", "10.00", {"total": "RM 9.00"})
