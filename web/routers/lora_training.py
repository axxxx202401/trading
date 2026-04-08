"""Web：生成 LoRA 训练样本（历史 K 线）与触发本机训练流水线。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from web.deps import require_token
from web.services import lora_web_training as lwt
from web.settings import get_settings

router = APIRouter(prefix="/lora-training", tags=["lora-training"])


class LoraJobForce(BaseModel):
    """与 lora_web_training 中任务锁配合：强制时清除 building/training 状态后重开。"""
    force: bool = Field(
        default=False,
        description="已有生成/训练任务时是否强制重置状态并启动（训练长跑中慎用，可能并行）",
    )


class BuildDatasetBody(LoraJobForce):
    days: int = Field(default=30, ge=1, le=90, description="回溯天数")
    symbols: list[str] | None = Field(
        default=None,
        description="默认 BTCUSDT,ETHUSDT,SOLUSDT",
    )
    step_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="采样步长（小时）。24=每天一个锚点；12=每半天",
    )
    append_to_auto: bool = Field(
        default=True,
        description="同时追加到 train_auto_append.jsonl，便于与现有样本一并 merge",
    )


class TrainBody(LoraJobForce):
    merge_auto: bool = Field(default=True, description="先合并 train_auto_append → train.jsonl")
    run_fuse: bool = Field(default=True, description="训练后执行 mlx_lm.fuse")


class OneClickBody(BuildDatasetBody, TrainBody):
    """一键：先按 BuildDatasetBody 生成样本，再合并并训练 + fuse。"""


@router.post("/one-click")
def one_click(
    body: OneClickBody,
    _: str = Depends(require_token),
):
    """一键：后台顺序执行「生成样本 → merge → lora_train → fuse」。"""
    s = get_settings()
    root = Path(s.trading_root)
    ok = lwt.start_one_click_thread(
        root,
        force=body.force,
        days=body.days,
        symbols=body.symbols,
        step_hours=body.step_hours,
        append_to_auto=body.append_to_auto,
        merge_auto=body.merge_auto,
        run_fuse=body.run_fuse,
    )
    if not ok:
        raise HTTPException(
            status_code=409,
            detail="已有任务在运行（生成或训练中）。可轮询 GET /lora-training/job；"
            "或 POST 时传 force=true 强制重开；building 超过 45 分钟无更新会自动允许新任务。",
        )
    return {
        "ok": True,
        "message": "已开始一键流水线（生成样本 → 训练 → fuse），请轮询 GET /lora-training/job",
    }


@router.get("/preflight")
def preflight(_: str = Depends(require_token)):
    """训练前环境提示（MLX Python 是否在 web/.env 配置）。"""
    s = get_settings()
    mp = (s.mlx_python or "").strip()
    return {
        "mlx_python_configured": bool(mp),
        "mlx_python": mp if mp else None,
        "hint": (
            "已在 web/.env 设置 MLX_PYTHON"
            if mp
            else "建议在 web/.env 设置 MLX_PYTHON=…/python（3.12 venv），避免 conda 3.13 下 metallib 失败"
        ),
    }


@router.post("/build-dataset")
def build_dataset(
    body: BuildDatasetBody,
    _: str = Depends(require_token),
):
    s = get_settings()
    root = Path(s.trading_root)
    ok = lwt.start_build_thread(
        root,
        force=body.force,
        days=body.days,
        symbols=body.symbols,
        step_hours=body.step_hours,
        append_to_auto=body.append_to_auto,
    )
    if not ok:
        raise HTTPException(status_code=409, detail="已有任务在运行。可传 force=true 或等待 building 超时（约 45 分钟无更新）。")
    return {"ok": True, "message": "已开始后台生成样本，请轮询 GET /lora-training/job"}


@router.post("/run-train")
def run_train(
    body: TrainBody,
    _: str = Depends(require_token),
):
    s = get_settings()
    root = Path(s.trading_root)
    ok = lwt.start_train_thread(
        root,
        force=body.force,
        merge_auto=body.merge_auto,
        run_fuse=body.run_fuse,
    )
    if not ok:
        raise HTTPException(
            status_code=409,
            detail="已有任务在运行（训练中无法自动超时，需 force=true 或 DELETE /lora-training/job-state）。",
        )
    return {"ok": True, "message": "已开始后台训练，请轮询 GET /lora-training/job"}


@router.delete("/job-state")
def clear_job_state(_: str = Depends(require_token)):
    """清除任务状态文件（无法停止已在跑的线程；用于解除 409 残留）。"""
    s = get_settings()
    lwt.reset_job_state(Path(s.trading_root))
    return {"ok": True, "message": "状态已清除"}


@router.get("/job")
def job_status(_: str = Depends(require_token)):
    s = get_settings()
    return lwt.get_job_state(Path(s.trading_root))


@router.get("/log")
def train_log(
    tail: int = 200,
    _: str = Depends(require_token),
):
    s = get_settings()
    t = max(10, min(tail, 2000))
    return {"tail": lwt.read_log_tail(Path(s.trading_root), t)}
