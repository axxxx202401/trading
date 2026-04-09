"""保本附近 SL 不应误报 SL_TOO_CLOSE（避免与动态修正抢撤单）。"""
from risk.sl_tp_sanity import validate_sl_tp


def test_breakeven_sl_not_flagged_too_close():
    entry = 84.46
    atr = 0.45
    sl = 84.36
    tp = 85.2
    issues = validate_sl_tp("LONG", entry, sl, tp, atr)
    codes = [i.code for i in issues]
    assert "SL_TOO_CLOSE" not in codes


def test_sl_too_close_still_when_far_from_entry():
    entry = 84.46
    atr = 0.45
    sl = 84.35
    tp = 86.0
    issues = validate_sl_tp("LONG", entry, sl, tp, atr)
    assert any(i.code == "SL_TOO_CLOSE" for i in issues)
