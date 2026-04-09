"""SL/TP 微小差异跳过重挂。"""
from risk.sl_tp_sanity import should_skip_sl_tp_rehang


def test_skip_eth_like_tiny_delta():
    entry = 2245.0
    atr = 35.0
    assert should_skip_sl_tp_rehang(
        entry,
        old_sl=2193.19,
        new_sl=2192.96,
        old_tp=2298.19,
        new_tp=2298.43,
        atr_value=atr,
    )


def test_no_skip_material_change():
    entry = 2245.0
    atr = 35.0
    assert not should_skip_sl_tp_rehang(
        entry,
        old_sl=2100.0,
        new_sl=2192.96,
        old_tp=2298.19,
        new_tp=2350.0,
        atr_value=atr,
    )


def test_stricter_entry_frac_requires_smaller_delta():
    entry = 2245.0
    atr = 35.0
    # 默认会 skip 的微小差
    assert should_skip_sl_tp_rehang(
        entry, 2193.0, 2192.96, 2298.0, 2298.43, atr,
    )
    # 把入场比例阈值压到极小：同样价差可能不再视为「可跳过」
    assert not should_skip_sl_tp_rehang(
        entry, 2193.0, 2192.96, 2298.0, 2298.43, atr,
        entry_frac=1e-8,
        atr_mult=0.001,
        abs_floor=0.01,
    )
