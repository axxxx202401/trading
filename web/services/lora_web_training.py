"""
Web 控制台：从币安拉取历史 K 线生成 LoRA 样本，并可选触发本机 mlx_lm 训练流水线。
使用 market_client（主网）拉 K 线，与 charts 一致。
"""
from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_job: dict[str, Any] | None = None

# 仅用于 status=building（拉 K 线阶段会频繁更新）；training 可能数小时无更新，不按时间自动放行
JOB_STALE_BUILDING_SECONDS = 45 * 60

# 与 LLM_LOCAL.md 一致
INTERVAL_SPECS = ("1m", "3m", "15m", "1h", "4h", "1d")
LIMITS = {"1m": 60, "3m": 40, "15m": 32, "1h": 48, "4h": 42, "1d": 35}


def _job_path(trading_root: Path) -> Path:
    return trading_root / "data" / "lora" / "web_training_job.json"


def _log_path(trading_root: Path) -> Path:
    return trading_root / "data" / "lora" / "web_training.log"


def _write_state(trading_root: Path, state: dict[str, Any]) -> None:
    p = _job_path(trading_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _is_stale_building_job(st: dict[str, Any]) -> bool:
    """building 阶段久无更新 → 可能崩溃；training 不用此法判定。"""
    if st.get("status") != "building":
        return False
    ua = st.get("updated_at")
    if not ua:
        return True
    try:
        s = str(ua).replace("Z", "+00:00") if str(ua).endswith("Z") else str(ua)
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt).total_seconds()
        return age > JOB_STALE_BUILDING_SECONDS
    except Exception:
        return True


def _reset_job_state(trading_root: Path) -> None:
    """清除内存与磁盘任务状态（用于过期任务或用户强制重开）。"""
    global _job
    with _lock:
        _job = None
    p = _job_path(trading_root)
    if p.is_file():
        try:
            p.unlink()
        except OSError:
            pass


def reset_job_state(trading_root: Path) -> None:
    """对外：解除 409 残留状态（不终止已在跑的子线程）。"""
    _reset_job_state(trading_root)


def clear_stale_job_state_on_process_start(trading_root: Path) -> None:
    """新进程启动时调用：磁盘上若仍为 building/training，上一进程的线程已不存在，视为陈旧并清除。

    否则仅重启 Web（未删 json）会一直 409，与是否用 scripts/start_web.sh 无关。
    """
    p = _job_path(trading_root)
    if not p.is_file():
        return
    try:
        with open(p, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return
    if st.get("status") in ("building", "training"):
        logger.info(
            "LoRA: 清除上一进程残留的 %s 任务状态（进程重启后无对应后台线程）",
            st.get("status"),
        )
        _reset_job_state(trading_root)


def get_job_state(trading_root: Path) -> dict[str, Any]:
    with _lock:
        if _job is not None:
            return dict(_job)
    p = _job_path(trading_root)
    if p.is_file():
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"status": "idle", "message": ""}


def _job_blocks_new_task(st: dict[str, Any]) -> bool:
    """是否应拒绝新 POST。building 且超时视为可覆盖；training 仅 force 可覆盖。"""
    s = st.get("status")
    if s not in ("building", "training"):
        return False
    if s == "building" and _is_stale_building_job(st):
        return False
    return True


def _set_job(trading_root: Path, **kw: Any) -> None:
    global _job
    with _lock:
        base = dict(_job) if _job else {}
        base.update(kw)
        base["updated_at"] = datetime.now(timezone.utc).isoformat()
        _job = base
        _write_state(trading_root, base)


def fetch_klines_before(
    client: Any,
    symbol: str,
    interval: str,
    end_ms: int,
    limit: int,
) -> list[list]:
    return client.get_klines(
        symbol=symbol,
        interval=interval,
        limit=min(limit, 1500),
        end_time=end_ms,
    )


def _merge_auto_append_python(trading_root: Path) -> dict[str, Any]:
    """等价于 merge_auto_lora_samples.sh，使用项目根路径。"""
    auto = trading_root / "data" / "lora" / "train_auto_append.jsonl"
    main = trading_root / "data" / "lora" / "train.jsonl"
    main.parent.mkdir(parents=True, exist_ok=True)
    if not auto.is_file() or auto.stat().st_size == 0:
        return {"merged_lines": 0, "message": "train_auto_append 为空，跳过合并"}
    n = sum(1 for _ in open(auto, encoding="utf-8"))
    bak = main.with_suffix(main.suffix + f".bak.{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}")
    if main.is_file() and main.stat().st_size > 0:
        import shutil

        shutil.copy2(main, bak)
    with open(main, "a", encoding="utf-8") as out:
        with open(auto, encoding="utf-8") as inf:
            out.write(inf.read())
    open(auto, "w").close()
    return {"merged_lines": n, "backup": str(bak) if bak.is_file() else None}


def run_build_dataset(
    trading_root: Path,
    *,
    days: int = 30,
    symbols: list[str] | None = None,
    step_hours: int = 24,
    append_to_auto: bool = True,
    sleep_between_calls: float = 0.06,
    suppress_final_done: bool = False,
) -> None:
    from llm.prompts import SYSTEM_TRADING_ASSISTANT
    from llm.synthetic_market_sample import (
        build_user_message,
        summarize_kline_rows,
        synthetic_assistant_json,
    )
    from web.services.binance_service import get_market_client

    symbols = [s.strip().upper() for s in (symbols or ["BTCUSDT", "ETHUSDT", "SOLUSDT"])]
    days = max(1, min(days, 90))
    step_hours = max(1, min(step_hours, 168))
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - days * 86400 * 1000

    out_file = trading_root / "data" / "lora" / "train_web_generated.jsonl"
    out_file.parent.mkdir(parents=True, exist_ok=True)

    client = get_market_client(trading_root)
    lines_written = 0
    anchors: list[int] = []
    t = start_ms
    while t < end_ms:
        anchors.append(t)
        t += step_hours * 3600 * 1000

    total_steps = len(anchors) * len(symbols)
    step_i = 0

    _set_job(
        trading_root,
        status="building",
        phase="dataset",
        total_steps=total_steps,
        current_step=0,
        lines_written=0,
        message="拉取 K 线并生成样本",
    )

    try:
        with open(out_file, "w", encoding="utf-8") as fout:
            for anchor in anchors:
                as_of = datetime.fromtimestamp(anchor / 1000, tz=timezone.utc)
                as_of_iso = as_of.strftime("%Y-%m-%dT%H:%M:%SZ")
                for sym in symbols:
                    step_i += 1
                    snapshots: dict[str, Any] = {}
                    ok = True
                    for iv in INTERVAL_SPECS:
                        time.sleep(sleep_between_calls)
                        try:
                            rows = fetch_klines_before(
                                client,
                                sym,
                                iv,
                                anchor,
                                LIMITS[iv],
                            )
                            snapshots[iv] = summarize_kline_rows(rows, iv)
                        except Exception as e:
                            snapshots[iv] = {"interval": iv, "error": str(e)}
                            ok = False
                            logger.warning("kline %s %s %s: %s", sym, iv, anchor, e)

                    user_text = build_user_message(sym, as_of_iso, snapshots)
                    assistant_text = synthetic_assistant_json(sym, snapshots)
                    sample = {
                        "messages": [
                            {"role": "system", "content": SYSTEM_TRADING_ASSISTANT},
                            {"role": "user", "content": user_text},
                            {"role": "assistant", "content": assistant_text},
                        ]
                    }
                    fout.write(json.dumps(sample, ensure_ascii=False) + "\n")
                    lines_written += 1

                    if append_to_auto:
                        auto_p = trading_root / "data" / "lora" / "train_auto_append.jsonl"
                        auto_p.parent.mkdir(parents=True, exist_ok=True)
                        with open(auto_p, "a", encoding="utf-8") as fa:
                            fa.write(json.dumps(sample, ensure_ascii=False) + "\n")

                    _set_job(
                        trading_root,
                        status="building",
                        phase="dataset",
                        total_steps=total_steps,
                        current_step=step_i,
                        lines_written=lines_written,
                        last_symbol=sym,
                        last_as_of=as_of_iso,
                        last_ok=ok,
                    )

        if suppress_final_done:
            _set_job(
                trading_root,
                status="training",
                phase="dataset_ready",
                mode="one_click",
                total_steps=total_steps,
                current_step=step_i,
                lines_written=lines_written,
                output_file=str(out_file),
                append_to_auto=append_to_auto,
                message=f"已生成 {lines_written} 条样本，接着执行训练…",
            )
        else:
            _set_job(
                trading_root,
                status="done",
                phase="dataset",
                mode="build_only",
                total_steps=total_steps,
                current_step=step_i,
                lines_written=lines_written,
                output_file=str(out_file),
                append_to_auto=append_to_auto,
                message=f"已生成 {lines_written} 条样本 → {out_file.name}",
            )
    except Exception as e:
        logger.exception("build dataset failed")
        _set_job(
            trading_root,
            status="error",
            phase="dataset",
            message=str(e),
        )


def run_one_click_pipeline(
    trading_root: Path,
    *,
    days: int = 30,
    symbols: list[str] | None = None,
    step_hours: int = 24,
    append_to_auto: bool = True,
    merge_auto: bool = True,
    run_fuse: bool = True,
) -> None:
    """一键：生成样本 → 合并 auto_append → 训练 → fuse（同一线程顺序执行）。"""
    _set_job(
        trading_root,
        status="building",
        phase="one_click",
        mode="one_click",
        message="一键任务：正在拉取 K 线并生成样本…",
    )
    try:
        run_build_dataset(
            trading_root,
            days=days,
            symbols=symbols,
            step_hours=step_hours,
            append_to_auto=append_to_auto,
            suppress_final_done=True,
        )
        st = get_job_state(trading_root)
        if st.get("status") == "error":
            return
        _set_job(
            trading_root,
            status="training",
            phase="train",
            mode="one_click",
            message="一键任务：样本就绪，开始 LoRA 训练与 fuse…",
        )
        run_train_pipeline(trading_root, merge_auto=merge_auto, run_fuse=run_fuse)
    except Exception as e:
        logger.exception("one-click pipeline")
        _set_job(trading_root, status="error", phase="one_click", message=str(e))


def run_train_pipeline(
    trading_root: Path,
    *,
    merge_auto: bool = True,
    run_fuse: bool = True,
) -> None:
    import os

    log_file = _log_path(trading_root)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    def _log(msg: str) -> None:
        line = f"{datetime.now(timezone.utc).isoformat()} {msg}\n"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line)
        logger.info(msg)

    _set_job(
        trading_root,
        status="training",
        phase="train",
        message="训练中（日志见 data/lora/web_training.log）",
    )

    try:
        env = os.environ.copy()
        try:
            from web.settings import get_settings

            mp = getattr(get_settings(), "mlx_python", None)
            if mp and str(mp).strip():
                env["MLX_PYTHON"] = str(mp).strip()
        except Exception:
            pass

        pipeline = trading_root / "scripts" / "run_lora_pipeline.sh"
        train_sh = trading_root / "scripts" / "lora_train.example.sh"
        if not train_sh.is_file():
            raise RuntimeError(f"未找到 {train_sh}")

        if run_fuse:
            if not pipeline.is_file():
                raise RuntimeError(f"未找到 {pipeline}")
            # merge_auto: 先合并 auto_append 再 train+fuse；否则仅对当前 train.jsonl 训练
            args = ["bash", str(pipeline)]
            if not merge_auto:
                args.append("--no-merge")
            _log(f"执行: {' '.join(args)}")
        else:
            if merge_auto:
                _log("merge train_auto_append → train.jsonl …")
                _log(str(_merge_auto_append_python(trading_root)))
            args = ["bash", str(train_sh)]
            _log("仅训练（不 fuse），执行 lora_train.example.sh …")

        r = subprocess.run(
            args,
            cwd=str(trading_root),
            capture_output=True,
            text=True,
            timeout=86400,
            env=env,
        )
        _log("stdout:\n" + (r.stdout or "")[-16000:])
        if r.stderr:
            _log("stderr:\n" + (r.stderr or "")[-8000:])
        if r.returncode != 0:
            raise RuntimeError(
                f"脚本退出码 {r.returncode}；请确认已 pip install 'mlx-lm[train]' 且 train.jsonl 非空"
            )

        fused = trading_root / "data" / "lora" / "fused_model"
        _set_job(
            trading_root,
            status="done",
            phase="train",
            message="完成。请在 oMLX 加载 fused_model（见 docs/LLM_LOCAL.md）",
            fused_model=str(fused) if run_fuse else None,
        )
    except Exception as e:
        logger.exception("train pipeline")
        _set_job(trading_root, status="error", phase="train", message=str(e))


def start_build_thread(
    trading_root: Path,
    *,
    force: bool = False,
    **kwargs: Any,
) -> bool:
    st = get_job_state(trading_root)
    if _job_blocks_new_task(st):
        if not force:
            return False
        logger.warning("LoRA: force 重置任务状态后启动 build")
        _reset_job_state(trading_root)

    _set_job(
        trading_root,
        status="building",
        phase="queued",
        message="任务已排队，即将拉取 K 线…",
    )

    def _run() -> None:
        try:
            run_build_dataset(trading_root, **kwargs)
        finally:
            pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return True


def start_train_thread(trading_root: Path, *, force: bool = False, **kwargs: Any) -> bool:
    st = get_job_state(trading_root)
    if _job_blocks_new_task(st):
        if not force:
            return False
        logger.warning("LoRA: force 重置任务状态后启动 train")
        _reset_job_state(trading_root)

    _set_job(
        trading_root,
        status="training",
        phase="queued",
        message="训练任务已排队…",
    )

    def _run() -> None:
        try:
            run_train_pipeline(trading_root, **kwargs)
        finally:
            pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return True


def start_one_click_thread(trading_root: Path, *, force: bool = False, **kwargs: Any) -> bool:
    st = get_job_state(trading_root)
    if _job_blocks_new_task(st):
        if not force:
            return False
        logger.warning("LoRA: force 重置任务状态后启动 one-click")
        _reset_job_state(trading_root)

    _set_job(
        trading_root,
        status="building",
        phase="queued",
        mode="one_click",
        message="一键任务已排队…",
    )

    def _run() -> None:
        try:
            run_one_click_pipeline(trading_root, **kwargs)
        finally:
            pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return True


def read_log_tail(trading_root: Path, n: int = 200) -> str:
    p = _log_path(trading_root)
    if not p.is_file():
        return ""
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except OSError:
        return ""
