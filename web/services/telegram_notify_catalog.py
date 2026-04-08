"""
Telegram `send_trade_event` 事件键说明与默认值（与 engine/telegram_notifier.should_notify 一致）。

用于 Web「运行时设置」展示开关；未写入 DB 的键沿用代码默认。
"""
from __future__ import annotations

# (event_key, 中文说明, 未在 notify 中配置时的默认是否发送)
TELEGRAM_NOTIFY_CATALOG: list[tuple[str, str, bool]] = [
    ("alert_ws", "运维：行情 WebSocket 断开/恢复", True),
    ("alert_daily_loss", "运维：今日(UTC)费后净额达日亏阈值", True),
    ("alert_main_loop", "运维：主循环异常短时堆积", True),
    ("algo_sl_tp", "条件单已挂（开仓/重挂/补挂/对账/补仓后等新 SL·TP algoId）", True),
    ("sl_tp_adjust", "锚点变更：撤单待重挂（参数调整前预告）", True),
    ("sl_tp_ensure", "兜底补挂：缺 SL/TP 前撤单预告", True),
    ("risk_alert", "风控告警（补挂/重挂失败等）", True),
    ("scale_in", "补仓成交摘要", True),
    ("market_submit", "市价下单 API 回显", False),
    ("position_ready", "开仓完成（入场价与计划 SL/TP）", True),
    ("limit_placed", "限价挂单 GTX", True),
    ("limit_fill_detail", "限价成交明细", False),
    ("cancel_orders", "平仓前撤销全部挂单", False),
    ("close_full", "全平成交", True),
    ("close_partial", "部分平仓", True),
    ("generic", "未分类文案（_tg 直发）", True),
]


def catalog_as_json() -> list[dict[str, str | bool]]:
    return [
        {"key": k, "label": label, "default": d}
        for k, label, d in TELEGRAM_NOTIFY_CATALOG
    ]
