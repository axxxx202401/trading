"""
币安 U 本位永续合约 REST API 客户端
覆盖: 账户、交易、行情、市场数据
"""
from __future__ import annotations

import json
import logging
from typing import Any

import requests

from .config import BinanceConfig
from .utils import (
    build_query_string,
    format_price,
    format_quantity,
    get_precision,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)
# U 本位合约 REST 全量请求/响应追踪（写入 trading.log 等根 logger 配置的文件）
fapi_trace = logging.getLogger("binance.fapi")

_FAPI_BODY_MAX = 12000


def _redact_request_url(url: str) -> str:
    if "signature=" in url:
        base = url.split("signature=")[0].rstrip("&")
        return base + "&signature=***"
    return url if len(url) <= 1200 else url[:1200] + "..."


def _fmt_response_body(data: Any, max_len: int = _FAPI_BODY_MAX) -> str:
    try:
        if data is None:
            return "(null)"
        s = json.dumps(data, ensure_ascii=False, default=str)
    except Exception:
        s = str(data)
    if len(s) > max_len:
        return s[:max_len] + f"... [已截断 原长={len(s)}]"
    return s


class BinanceClient:
    """币安 U 本位合约 REST 客户端"""

    def __init__(
        self,
        config: BinanceConfig,
        rest_url: str | None = None,
        api_key: str | None = None,
        secret_key: str | None = None,
    ):
        self.config = config
        self.base_url = rest_url if rest_url is not None else config.rest_url
        self.api_key = api_key if api_key is not None else config.api_key
        self.secret_key = secret_key if secret_key is not None else config.secret_key
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "X-MBX-APIKEY": self.api_key,
        })
        self.dual_position_mode = bool(
            getattr(config, "dual_position_mode", False),
        )
        self.sync_dual_position_mode_from_exchange()

    def sync_dual_position_mode_from_exchange(self) -> None:
        """
        从 GET /fapi/v1/positionSide/dual 同步双向持仓开关。

        若本地与交易所不一致（例如仅改了网页「持仓模式」未改 .env），algo 条件单会带错
        positionSide，币安返回 -4061。同步后以交易所为准。
        """
        cfg_dual = self.dual_position_mode
        try:
            ex_dual = self.get_dual_position_mode()
            if ex_dual != cfg_dual:
                logger.warning(
                    "持仓模式与交易所不一致: 本地 dual_position_mode=%s，"
                    "交易所 dualSidePosition=%s — 已以交易所为准",
                    cfg_dual,
                    ex_dual,
                )
            self.dual_position_mode = ex_dual
            if hasattr(self.config, "dual_position_mode"):
                self.config.dual_position_mode = ex_dual
        except Exception as e:
            logger.warning(
                "无法从交易所同步持仓模式，沿用 dual_position_mode=%s: %s",
                cfg_dual,
                e,
            )

    def ps_for_direction(self, direction: str) -> str:
        """
        单向持仓：BOTH；双向(对冲)：开仓/平仓腿用 LONG 或 SHORT。
        direction: LONG / SHORT
        """
        if not self.dual_position_mode:
            return "BOTH"
        return "LONG" if direction == "LONG" else "SHORT"

    def get_dual_position_mode(self) -> bool:
        """GET /fapi/v1/positionSide/dual"""
        data = self._get("/fapi/v1/positionSide/dual", signed=True)
        v = data.get("dualSidePosition")
        if isinstance(v, bool):
            return v
        return str(v).lower() == "true"

    def set_dual_position_mode(self, enabled: bool) -> dict:
        """
        POST /fapi/v1/positionSide/dual
        切换前须无持仓、无挂单（否则 API 报错）。
        """
        return self._post(
            "/fapi/v1/positionSide/dual",
            params={"dualSidePosition": "true" if enabled else "false"},
        )

    def get_position_for_side(self, symbol: str, direction: str) -> dict | None:
        """
        取该合约指定方向的持仓行。

        - 单向持仓：positionSide=BOTH，多仓 positionAmt>0、空仓 positionAmt<0。
        - 双向(对冲)：positionSide 为 LONG / SHORT，数量一般为正。
        - 若本地 dual_position_mode=true 但交易所仍为单向，会只出现 BOTH 行；
          必须同时识别 BOTH，否则 has_open_position(SHORT) 会误判为无仓（-4509）。
        """
        result = self._get(
            "/fapi/v2/positionRisk",
            params={"symbol": symbol},
            signed=True,
        )
        for p in result:
            if p.get("symbol") != symbol:
                continue
            amt = float(p.get("positionAmt", 0))
            if abs(amt) < 1e-12:
                continue
            ps = p.get("positionSide", "BOTH")

            if ps == "LONG":
                if direction == "LONG":
                    return p
            elif ps == "SHORT":
                if direction == "SHORT":
                    return p
            else:
                # BOTH = 单向持仓
                if direction == "LONG" and amt > 0:
                    return p
                if direction == "SHORT" and amt < 0:
                    return p
        return None

    # ─── 内部请求方法 ────────────────────────────────────────

    def _request(
        self,
        method: str,
        endpoint: str,
        signed: bool = False,
        params: dict | None = None,
    ) -> Any:
        params = params or {}
        url = f"{self.base_url}{endpoint}"

        if signed:
            qs = build_query_string(params, self.secret_key)
            url = f"{url}?{qs}"
            params = None
        else:
            if params:
                url = f"{url}?{'&'.join(f'{k}={v}' for k, v in params.items())}"
                params = None

        trace_fapi = "/fapi/" in url
        if trace_fapi:
            fapi_trace.info("[FAPI] REQ %s %s", method, _redact_request_url(url))

        try:
            resp = self.session.request(method, url, timeout=10)
            try:
                data = resp.json()
            except ValueError:
                data = None

            # HTTP 400 但属正常业务，不抛错：
            # -4046 已是目标保证金模式等
            # -4067 存在挂单/条件单时无法切换保证金或持仓相关设置（全仓通常已是 CROSSED，可忽略）
            if resp.status_code == 400 and isinstance(data, dict):
                c = data.get("code")
                if c is not None:
                    ci = int(c)
                    if ci == -4046:
                        logger.info(
                            "%s 已满足: %s",
                            endpoint, data.get("msg", "").strip() or data,
                        )
                        if trace_fapi:
                            fapi_trace.info(
                                "[FAPI] RESP %s %s HTTP=400 body=%s",
                                method, endpoint, _fmt_response_body(data),
                            )
                        return data
                    if ci == -4067:
                        logger.info(
                            "%s 跳过: %s（有挂单时交易所禁止改保证金/持仓类设置，保持现状即可）",
                            endpoint,
                            data.get("msg", "").strip() or data,
                        )
                        if trace_fapi:
                            fapi_trace.info(
                                "[FAPI] RESP %s %s HTTP=400 body=%s",
                                method, endpoint, _fmt_response_body(data),
                            )
                        return data

            if resp.status_code >= 400:
                try:
                    err_txt = resp.text[:8000]
                except Exception:
                    err_txt = ""
                logger.error(
                    "HTTP %s %s 响应体: %s",
                    resp.status_code, endpoint, err_txt,
                )
                if trace_fapi:
                    fapi_trace.info(
                        "[FAPI] RESP %s %s HTTP=%s body=%s",
                        method, endpoint, resp.status_code,
                        err_txt[:_FAPI_BODY_MAX]
                        + ("... [截断]" if len(err_txt) > _FAPI_BODY_MAX else ""),
                    )
            resp.raise_for_status()

            if data is None:
                try:
                    data = resp.json()
                except ValueError:
                    data = {}

            if trace_fapi:
                fapi_trace.info(
                    "[FAPI] RESP %s %s HTTP=%s body=%s",
                    method,
                    endpoint,
                    resp.status_code,
                    _fmt_response_body(data),
                )

            if isinstance(data, dict) and data.get("code") and int(data["code"]) < 0:
                logger.error("API 错误: %s", data)
                raise Exception(f"API 错误 [{data['code']}]: {data.get('msg', '')}")

            return data

        except (ValueError, KeyError) as e:
            logger.debug("响应解析失败: %s %s → %s", method, endpoint, e)
            raise
        except requests.exceptions.RequestException as e:
            logger.debug("请求失败: %s %s → %s", method, endpoint, e)
            raise

    def _get(self, endpoint: str, params: dict | None = None, signed: bool = False):
        return self._request("GET", endpoint, signed=signed, params=params)

    def _post(self, endpoint: str, params: dict | None = None, signed: bool = True):
        return self._request("POST", endpoint, signed=signed, params=params)

    def _delete(self, endpoint: str, params: dict | None = None, signed: bool = True):
        return self._request("DELETE", endpoint, signed=signed, params=params)

    # ─── 账户相关 ─────────────────────────────────────────────

    def get_balance(self) -> list[dict]:
        """查询账户余额"""
        return self._get("/fapi/v2/balance", signed=True)

    def get_usdt_balance(self) -> float:
        """获取 USDT 可用余额"""
        balances = self.get_balance()
        for b in balances:
            if b["asset"] == "USDT":
                return float(b["availableBalance"])
        return 0.0

    def get_account(self) -> dict:
        """查询账户信息（含持仓）"""
        return self._get("/fapi/v2/account", signed=True)

    def get_positions(self, symbol: str | None = None) -> list[dict]:
        """查询持仓"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        result = self._get("/fapi/v2/positionRisk", params=params, signed=True)
        return [p for p in result if float(p.get("positionAmt", 0)) != 0]

    def get_all_positions(self) -> list[dict]:
        """查询所有持仓（含零仓位）"""
        return self._get("/fapi/v2/positionRisk", signed=True)

    def has_open_position(self, symbol: str, direction: str | None = None) -> bool:
        """
        是否仍有对应方向持仓（Algo 减仓/closePosition 在无仓时会报 -4509）。
        direction: LONG / SHORT / None 表示任意非零仓。
        """
        if direction is not None:
            return self.get_position_for_side(symbol, direction) is not None
        try:
            rows = self.get_positions(symbol)
        except Exception:
            return False
        return len(rows) > 0

    # ─── 合约配置 ─────────────────────────────────────────────

    def set_leverage(self, symbol: str, leverage: int) -> dict:
        """设置杠杆倍数"""
        return self._post("/fapi/v1/leverage", params={
            "symbol": symbol,
            "leverage": leverage,
        })

    def set_margin_type(self, symbol: str, margin_type: str = "CROSSED") -> dict:
        """
        设置保证金模式
        margin_type: ISOLATED / CROSSED
        （已是目标模式时 API 返回 -4046，由 _request 按正常情况处理）
        """
        return self._post("/fapi/v1/marginType", params={
            "symbol": symbol,
            "marginType": margin_type,
        })

    # ─── 交易相关 ─────────────────────────────────────────────

    def place_order(
        self,
        symbol: str,
        side: str,
        order_type: str = "LIMIT",
        quantity: float | None = None,
        price: float | None = None,
        position_side: str = "BOTH",
        time_in_force: str | None = None,
        reduce_only: bool = False,
        stop_price: float | None = None,
        close_position: bool = False,
        working_type: str | None = None,
        **kwargs,
    ) -> dict:
        """
        下单

        Args:
            symbol: 交易对 (BTCUSDT / ETHUSDT / SOLUSDT)
            side: BUY / SELL
            order_type: LIMIT / MARKET / STOP / STOP_MARKET /
                        TAKE_PROFIT / TAKE_PROFIT_MARKET /
                        TRAILING_STOP_MARKET
            quantity: 数量
            price: 限价单价格
            position_side: BOTH(单向持仓) / LONG / SHORT(双向持仓)
            time_in_force: GTC / IOC / FOK / GTX(PostOnly)
            reduce_only: 是否只减仓
            stop_price: 触发价格（止损止盈单）
            close_position: 是否触发后全部平仓
            working_type: MARK_PRICE / CONTRACT_PRICE，条件单触发价基准（永续建议 MARK_PRICE）
        """
        prec = get_precision(symbol)
        params: dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "type": order_type,
            "positionSide": position_side,
        }

        if quantity is not None:
            params["quantity"] = format_quantity(quantity, prec["qty"])

        if price is not None:
            params["price"] = format_price(price, prec["price"])

        if time_in_force:
            params["timeInForce"] = time_in_force
        elif order_type == "LIMIT":
            params["timeInForce"] = "GTC"

        if reduce_only and position_side == "BOTH":
            params["reduceOnly"] = "true"

        if stop_price is not None:
            params["stopPrice"] = format_price(stop_price, prec["price"])

        if close_position:
            params["closePosition"] = "true"

        if working_type:
            params["workingType"] = working_type

        params.update(kwargs)

        result = self._post("/fapi/v1/order", params=params)
        logger.info("下单成功: %s %s %s qty=%s", symbol, side, order_type, quantity)
        return result

    def market_open_long(self, symbol: str, quantity: float) -> dict:
        """市价开多"""
        return self.place_order(
            symbol,
            "BUY",
            "MARKET",
            quantity=quantity,
            position_side=self.ps_for_direction("LONG"),
        )

    def market_open_short(self, symbol: str, quantity: float) -> dict:
        """市价开空"""
        return self.place_order(
            symbol,
            "SELL",
            "MARKET",
            quantity=quantity,
            position_side=self.ps_for_direction("SHORT"),
        )

    def market_close_long(self, symbol: str, quantity: float) -> dict:
        """市价平多。

        勿传 reduceOnly：单向(BOTH)与双向(LONG/SHORT)下币安均可能报 -1106
        「Parameter 'reduceonly' sent when not required」。平仓意图由 side+positionSide 表达。
        """
        return self.place_order(
            symbol,
            "SELL",
            "MARKET",
            quantity=quantity,
            position_side=self.ps_for_direction("LONG"),
        )

    def market_close_short(self, symbol: str, quantity: float) -> dict:
        """市价平空。不传 reduceOnly，规则同 market_close_long。"""
        return self.place_order(
            symbol,
            "BUY",
            "MARKET",
            quantity=quantity,
            position_side=self.ps_for_direction("SHORT"),
        )

    def place_algo_conditional_order(
        self,
        symbol: str,
        side: str,
        order_type: str,
        trigger_price: float,
        quantity: float | None = None,
        close_position: bool = False,
        working_type: str = "MARK_PRICE",
        position_side: str | None = None,
    ) -> dict:
        """
        POST /fapi/v1/algoOrder — 条件单（新版接口，替代 /fapi/v1/order 上的 STOP_*）。
        触发价字段为 triggerPrice（非 stopPrice）。错误 -4120 时需走本接口。
        """
        prec = get_precision(symbol)
        ps = position_side if position_side is not None else (
            "BOTH" if not self.dual_position_mode else None
        )
        if ps is None:
            raise ValueError(
                "双向持仓模式下 Algo 条件单必须显式传入 position_side (LONG/SHORT)",
            )
        params: dict[str, Any] = {
            "algoType": "CONDITIONAL",
            "symbol": symbol,
            "side": side,
            "positionSide": ps,
            "type": order_type,
            "triggerPrice": format_price(trigger_price, prec["price"]),
            "workingType": working_type,
            # 显式 GTC，避免测试网/默认走到 GTE 等仅允许有仓时使用的 TIF（-4509）
            "timeInForce": "GTC",
        }
        if close_position:
            params["closePosition"] = "true"
        else:
            if quantity is not None:
                params["quantity"] = format_quantity(quantity, prec["qty"])
                # 不传 reduceOnly：官方规定 Hedge Mode 禁止；One-way 下由 side+positionSide 表达减仓；
                # 与 market_close_* 一致，避免 -1106。
        result = self._post("/fapi/v1/algoOrder", params=params)
        logger.info(
            "条件单已提交(algo): %s %s %s trigger=%s algoId=%s",
            symbol, side, order_type, params["triggerPrice"],
            result.get("algoId", "?"),
        )
        return result

    def place_stop_loss(
        self,
        symbol: str,
        side: str,
        stop_price: float,
        quantity: float | None = None,
        close_position: bool = True,
        working_type: str = "MARK_PRICE",
        position_side: str | None = None,
    ) -> dict:
        """挂止损市价触发单（Algo API）"""
        return self.place_algo_conditional_order(
            symbol,
            side,
            "STOP_MARKET",
            stop_price,
            quantity=quantity,
            close_position=close_position,
            working_type=working_type,
            position_side=position_side,
        )

    def place_take_profit(
        self,
        symbol: str,
        side: str,
        stop_price: float,
        quantity: float | None = None,
        close_position: bool = False,
        working_type: str = "MARK_PRICE",
        position_side: str | None = None,
    ) -> dict:
        """
        挂止盈市价触发单（Algo API）。

        - close_position=True：与网页「市价止盈 + 全部平仓」一致，无数量字段。
        - close_position=False + quantity：部分止盈（如平 50%）；algo 单不传 reduceOnly。
        """
        return self.place_algo_conditional_order(
            symbol,
            side,
            "TAKE_PROFIT_MARKET",
            stop_price,
            quantity=quantity,
            close_position=close_position,
            working_type=working_type,
            position_side=position_side,
        )

    @staticmethod
    def batch_orders_result_ok(data: Any) -> bool:
        """batchOrders 返回列表时，逐项检查是否含 error code。"""
        if not isinstance(data, list) or len(data) < 1:
            return False
        for item in data:
            if not isinstance(item, dict):
                return False
            c = item.get("code")
            if c is not None and int(c) < 0:
                return False
        return True

    @staticmethod
    def algo_sl_tp_responses_ok(data: Any) -> bool:
        """两次 algoOrder 的应答列表：须各含 algoId。"""
        if not isinstance(data, list) or len(data) < 2:
            return False
        for item in data[:2]:
            if not isinstance(item, dict) or item.get("algoId") is None:
                return False
        return True

    def place_stop_take_profit_batch(
        self,
        symbol: str,
        direction: str,
        stop_loss_price: float,
        take_profit_price: float,
        tp_quantity: float,
        working_type: str = "MARK_PRICE",
        tp_full_close: bool = False,
    ) -> Any:
        """
        连续两次 POST /fapi/v1/algoOrder（止盈 + 止损）。
        顺序：先挂止盈再挂止损。

        tp_full_close=True：止盈与网页「市价止盈 + 全部平仓」一致（closePosition），
        避免部分减仓单在界面上被误解为「委托做空」。
        tp_full_close=False：按 tp_quantity 做部分止盈（不传 reduceOnly，见 place_algo_conditional_order）。
        """
        prec = get_precision(symbol)
        close_side = "SELL" if direction == "LONG" else "BUY"
        ps = self.ps_for_direction(direction)

        if not tp_full_close:
            q_tp = format_quantity(tp_quantity, prec["qty"])
            if float(q_tp) <= 0:
                raise ValueError(f"{symbol} 止盈数量无效: tp_quantity={tp_quantity} -> {q_tp}")
            # 1) 止盈（部分减仓）
            tp = self.place_algo_conditional_order(
                symbol,
                close_side,
                "TAKE_PROFIT_MARKET",
                take_profit_price,
                quantity=float(q_tp),
                close_position=False,
                working_type=working_type,
                position_side=ps,
            )
            tp_desc = f"TAKE_PROFIT_MARKET qty={q_tp}"
        else:
            # 1) 止盈（全平，与网页条件单「市价止盈 / 全部平仓」一致）
            tp = self.place_algo_conditional_order(
                symbol,
                close_side,
                "TAKE_PROFIT_MARKET",
                take_profit_price,
                close_position=True,
                working_type=working_type,
                position_side=ps,
            )
            tp_desc = "TAKE_PROFIT_MARKET closePosition=true"

        # 2) 止损（全平）
        sl = self.place_algo_conditional_order(
            symbol,
            close_side,
            "STOP_MARKET",
            stop_loss_price,
            close_position=True,
            working_type=working_type,
            position_side=ps,
        )
        logger.info(
            "%s SL+TP 均为 POST /fapi/v1/algoOrder(CONDITIONAL)："
            "止盈=%s trigger=%s；止损=STOP_MARKET closePosition trigger=%s",
            symbol,
            tp_desc,
            format_price(take_profit_price, prec["price"]),
            format_price(stop_loss_price, prec["price"]),
        )
        return [tp, sl]

    def cancel_order(self, symbol: str, order_id: int | None = None) -> dict:
        """撤单"""
        params: dict[str, Any] = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        return self._delete("/fapi/v1/order", params=params)

    def cancel_all_orders(self, symbol: str) -> dict:
        """撤销某交易对的普通挂单 + 全部 Algo 条件单（测试网/主网 SL/TP 多在 Algo）。"""
        out: dict[str, Any] = {"symbol": symbol}
        try:
            out["allOpenOrders"] = self._delete(
                "/fapi/v1/allOpenOrders", params={"symbol": symbol},
            )
        except Exception as e:
            out["allOpenOrders_error"] = str(e)
        try:
            out["algoOpenOrders"] = self._delete(
                "/fapi/v1/algoOpenOrders", params={"symbol": symbol},
            )
        except Exception as e:
            out["algoOpenOrders_error"] = str(e)
        return out

    def cancel_algo_order(self, symbol: str, algo_id: int | str) -> dict:
        """撤销单笔 Algo 条件单。DELETE ``/fapi/v1/algoOrder``。"""
        return self._delete(
            "/fapi/v1/algoOrder",
            params={"symbol": symbol, "algoId": int(algo_id)},
        )

    def cancel_open_algo_orders_for_position_side(
        self,
        symbol: str,
        position_side: str,
    ) -> dict[str, Any]:
        """
        双向持仓：仅撤销该合约指定 ``positionSide``（LONG/SHORT）上的 Algo 条件单，
        不影响另一腿的止盈止损。

        ``BOTH``（单向持仓）时撤销该合约下全部 Algo 条件单（与 ``cancel_all_orders`` 中 algo 部分等效）。
        """
        out: dict[str, Any] = {
            "symbol": symbol,
            "position_side": position_side,
            "cancelled": [],
        }
        ps_target = str(position_side).upper()
        try:
            algos = self.get_open_algo_orders(symbol)
        except Exception as e:
            out["error"] = str(e)
            logger.warning("%s 列出 openAlgoOrders 失败: %s", symbol, e)
            return out
        for o in algos:
            ps = str(o.get("positionSide", "BOTH")).upper()
            if ps_target == "BOTH":
                match = True
            else:
                match = ps == ps_target
            if not match:
                continue
            aid = o.get("algoId")
            if aid is None:
                continue
            try:
                r = self.cancel_algo_order(symbol, aid)
                out["cancelled"].append({"algoId": aid, "response": r})
            except Exception as e:
                logger.debug("%s cancel algo %s: %s", symbol, aid, e)
                out["cancelled"].append({"algoId": aid, "error": str(e)})
        return out

    def get_order(self, symbol: str, order_id: int) -> dict:
        """查询订单"""
        return self._get("/fapi/v1/order", params={
            "symbol": symbol, "orderId": order_id,
        }, signed=True)

    def get_open_orders(self, symbol: str | None = None) -> list[dict]:
        """查询当前挂单"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._get("/fapi/v1/openOrders", params=params, signed=True)

    def get_open_algo_orders(
        self,
        symbol: str | None = None,
        algo_type: str | None = "CONDITIONAL",
    ) -> list[dict]:
        """
        查询 Algo 条件单（与 openOrders 互补；部分环境下 STOP/TP 仅出现在此接口）。
        GET /fapi/v1/openAlgoOrders
        """
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        if algo_type:
            params["algoType"] = algo_type
        return self._get("/fapi/v1/openAlgoOrders", params=params, signed=True)

    def get_all_orders(self, symbol: str, limit: int = 50) -> list[dict]:
        """查询历史订单"""
        return self._get("/fapi/v1/allOrders", params={
            "symbol": symbol, "limit": limit,
        }, signed=True)

    def get_user_trades(
        self,
        symbol: str,
        limit: int = 100,
        start_time: int | None = None,
        end_time: int | None = None,
        from_id: int | None = None,
    ) -> list[dict]:
        """
        账户成交明细（含手续费 realized PnL 等，见返回字段 commission / realizedPnl）
        GET /fapi/v1/userTrades
        """
        params: dict[str, Any] = {
            "symbol": symbol,
            "limit": min(limit, 1000),
        }
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        if from_id is not None:
            params["fromId"] = from_id
        return self._get("/fapi/v1/userTrades", params=params, signed=True)

    def get_income_history(
        self,
        symbol: str | None = None,
        income_type: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """
        资金流水：REALIZED_PNL / COMMISSION / FUNDING_FEE / TRANSFER 等
        GET /fapi/v1/income
        """
        params: dict[str, Any] = {"limit": min(limit, 1000)}
        if symbol:
            params["symbol"] = symbol
        if income_type:
            params["incomeType"] = income_type
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return self._get("/fapi/v1/income", params=params, signed=True)

    # ─── 行情数据 ─────────────────────────────────────────────

    def get_klines(
        self,
        symbol: str,
        interval: str = "4h",
        limit: int = 100,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> list[list]:
        """
        获取 K 线数据

        interval: 1m/3m/5m/15m/30m/1h/2h/4h/6h/8h/12h/1d/3d/1w/1M
        返回: [[open_time, open, high, low, close, volume, close_time, ...], ...]
        """
        params: dict[str, Any] = {
            "symbol": symbol,
            "interval": interval,
            "limit": limit,
        }
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time

        return self._get("/fapi/v1/klines", params=params)

    def get_ticker_price(self, symbol: str | None = None) -> Any:
        """获取最新价格"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._get("/fapi/v1/ticker/price", params=params)

    def get_ticker_24h(self, symbol: str | None = None) -> Any:
        """获取 24h 行情"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._get("/fapi/v1/ticker/24hr", params=params)

    def get_depth(self, symbol: str, limit: int = 20) -> dict:
        """获取订单簿"""
        return self._get("/fapi/v1/depth", params={
            "symbol": symbol, "limit": limit,
        })

    def get_recent_trades(self, symbol: str, limit: int = 100) -> list[dict]:
        """获取最近成交"""
        return self._get("/fapi/v1/trades", params={
            "symbol": symbol, "limit": limit,
        })

    # ─── 市场数据（策略使用）─────────────────────────────────

    def get_premium_index(self, symbol: str) -> dict:
        """
        期现溢价（标记价格 vs 指数价格）
        GET /fapi/v1/premiumIndex
        """
        return self._get("/fapi/v1/premiumIndex", params={"symbol": symbol})

    def get_funding_rate(self, symbol: str, limit: int = 10) -> list[dict]:
        """获取资金费率历史"""
        return self._get("/fapi/v1/fundingRate", params={
            "symbol": symbol, "limit": limit,
        })

    def get_open_interest(self, symbol: str) -> dict:
        """获取持仓量"""
        return self._get("/fapi/v1/openInterest", params={"symbol": symbol})

    def get_long_short_ratio(self, symbol: str, period: str = "4h", limit: int = 10) -> list[dict]:
        """
        获取大户多空比（测试网不支持此端点）

        period: 5m/15m/30m/1h/2h/4h/6h/12h/1d
        """
        try:
            return self._get("/futures/data/topLongShortPositionRatio", params={
                "symbol": symbol, "period": period, "limit": limit,
            })
        except Exception:
            return []

    def get_global_long_short_ratio(self, symbol: str, period: str = "4h", limit: int = 10) -> list[dict]:
        """
        获取全局多空账户比（散户情绪，可作为反向指标）

        返回: [{longShortRatio, longAccount, shortAccount, timestamp}, ...]
        """
        try:
            return self._get("/futures/data/globalLongShortAccountRatio", params={
                "symbol": symbol, "period": period, "limit": limit,
            })
        except Exception:
            return []

    def get_top_long_short_account_ratio(self, symbol: str, period: str = "4h", limit: int = 10) -> list[dict]:
        """
        获取大户多空账户比（聪明钱方向）

        返回: [{longShortRatio, longAccount, shortAccount, timestamp}, ...]
        """
        try:
            return self._get("/futures/data/topLongShortAccountRatio", params={
                "symbol": symbol, "period": period, "limit": limit,
            })
        except Exception:
            return []

    def get_taker_buy_sell_volume(self, symbol: str, period: str = "4h", limit: int = 10) -> list[dict]:
        """
        获取主动买卖量

        返回: [{buySellRatio, buyVol, sellVol, timestamp}, ...]
        """
        try:
            return self._get("/futures/data/takerlongshortRatio", params={
                "symbol": symbol, "period": period, "limit": limit,
            })
        except Exception:
            return []

    def get_open_interest_hist(self, symbol: str, period: str = "4h", limit: int = 10) -> list[dict]:
        """
        获取持仓量历史统计

        返回: [{sumOpenInterest, sumOpenInterestValue, timestamp}, ...]
        """
        try:
            return self._get("/futures/data/openInterestHist", params={
                "symbol": symbol, "period": period, "limit": limit,
            })
        except Exception:
            return []

    def get_force_orders(
        self,
        symbol: str | None = None,
        auto_close_type: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int = 50,
    ) -> list[dict]:
        """
        用户强平单历史（与网页「强平」相关）
        GET /fapi/v1/forceOrders
        auto_close_type: LIQUIDATION（强平） / ADL（自动减仓）
        """
        params: dict[str, Any] = {"limit": min(int(limit), 100)}
        if symbol:
            params["symbol"] = symbol
        if auto_close_type:
            params["autoCloseType"] = auto_close_type
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return self._get("/fapi/v1/forceOrders", params=params, signed=True)

    def get_exchange_info(self) -> dict:
        """获取交易规则和交易对信息"""
        return self._get("/fapi/v1/exchangeInfo")

    # ─── 用户数据流（WebSocket 用）───────────────────────────

    def create_listen_key(self) -> str:
        """创建 listenKey（用于 WebSocket 用户数据流）"""
        result = self._post("/fapi/v1/listenKey", params={}, signed=False)
        return result.get("listenKey", "")

    def keepalive_listen_key(self) -> dict:
        """延长 listenKey 有效期（每 30 分钟调用一次）"""
        return self._request("PUT", "/fapi/v1/listenKey", signed=False, params={})

    def close_listen_key(self) -> dict:
        """关闭 listenKey"""
        return self._delete("/fapi/v1/listenKey", params={}, signed=False)
