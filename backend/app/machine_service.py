"""机台运行状态机（本地模拟端）。
PLANNED → (CLEANING_PENDING → CLEANING →) AWAIT_ACCEPT → RUNNING → DONE
                                                              ↘ AWAIT_RECEIPT（回执丢失）→ 重发 → DONE
规则：
- 开机必须核实每件衣物均已批准且未被别批占用；
- 设备实际接收（accept）后衣物才记在机内；
- 清机需设备确认，清机中断须重新清机；
- 结束回执不等于已质检；回执缺失时衣物留在机内，不能质检、不能开下一批。
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from .clock import sim_now
from .events import log_event
from .models import (
    B_DONE, B_IN_PROGRESS, B_QUEUED, B_READY,
    Batch, BatchItem,
    G_APPROVED, G_BATCHED, G_IN_MACHINE, G_WASHED, Garment,
    Machine, MachineRun,
    R_AWAIT_ACCEPT, R_AWAIT_RECEIPT, R_CLEANING, R_CLEANING_PENDING, R_DONE, R_PLANNED, R_RUNNING,
)
from .scheduler import cleaning_minutes, schedule


def _active_run(db: Session, machine_id: int) -> MachineRun | None:
    return (
        db.query(MachineRun)
        .filter(
            MachineRun.machine_id == machine_id,
            MachineRun.status.notin_([R_PLANNED, R_DONE]),
        )
        .order_by(MachineRun.seq)
        .first()
    )


def commit_schedule(db: Session, machine: Machine, criterion: str, actor: str) -> list[MachineRun]:
    now = sim_now(db)
    if _active_run(db, machine.id):
        raise HTTPException(409, "设备有进行中的运行，不能重新排程")
    if db.query(MachineRun).filter_by(machine_id=machine.id, status=R_PLANNED).count():
        raise HTTPException(409, "已有未执行的排程，请先执行或清空")
    ready = db.query(Batch).filter_by(status=B_READY).all()
    if not ready:
        raise HTTPException(400, "没有就绪的洗衣批")
    entries = schedule(db, machine, ready, criterion, now)
    late = [e for e in entries if e["late"]]
    if late:
        codes = "、".join(e["batch"].code for e in late)
        raise HTTPException(409, f"按该准则排程将超出承诺期限：{codes}，请调整准则或期限")
    runs = []
    for i, e in enumerate(entries, start=1):
        run = MachineRun(
            machine_id=machine.id,
            batch_id=e["batch"].id,
            seq=i,
            planned_cleaning_minutes=e["cleaning_minutes"],
            planned_start=e["planned_start"],
            planned_finish=e["planned_finish"],
            status=R_PLANNED,
        )
        e["batch"].status = B_QUEUED
        db.add(run)
        runs.append(run)
        log_event(db, actor, "SCHEDULE_COMMIT",
                  f"批 {e['batch'].code} 排入第{i}位：计划开始 T+{e['planned_start']:.0f}，"
                  f"清机 {e['cleaning_minutes']} 分钟，计划完成 T+{e['planned_finish']:.0f}")
    db.flush()
    return runs


def start_next_run(db: Session, machine: Machine, actor: str) -> MachineRun:
    """启动队列中的下一批。开机核实：每件均已批准、属于本批、未被别批占用。"""
    if _active_run(db, machine.id):
        raise HTTPException(409, "上一批尚未完成，不能跳到下一批")
    run = (
        db.query(MachineRun)
        .filter_by(machine_id=machine.id, status=R_PLANNED)
        .order_by(MachineRun.seq)
        .first()
    )
    if not run:
        raise HTTPException(400, "没有待启动的排程")
    batch = run.batch
    problems = []
    items = db.query(BatchItem).filter_by(batch_id=batch.id).all()
    if not items:
        problems.append("批次为空")
    for it in items:
        g = db.get(Garment, it.garment_id)
        if g is None:
            problems.append(f"衣物 #{it.garment_id} 不存在")
            continue
        if g.approved_program_id is None:
            problems.append(f"衣物 {g.tag} 未经顾客批准程序")
        elif g.approved_program_id != batch.program_id:
            problems.append(f"衣物 {g.tag} 批准程序与批次程序不一致")
        if g.status != G_BATCHED:
            problems.append(f"衣物 {g.tag} 当前状态为 {g.status}，可能被别批占用或已变更")
        other = (
            db.query(BatchItem)
            .join(Batch, BatchItem.batch_id == Batch.id)
            .filter(
                BatchItem.garment_id == g.id,
                BatchItem.batch_id != batch.id,
                Batch.status.in_([B_READY, B_QUEUED, B_IN_PROGRESS]),
            )
            .count()
        )
        if other:
            problems.append(f"衣物 {g.tag} 被其他有效批次占用")
    if problems:
        raise HTTPException(409, "开机核实未通过：" + "；".join(problems))

    now = sim_now(db)
    need = cleaning_minutes(db, machine.last_program_id, batch.program_id)
    run.planned_cleaning_minutes = need  # 以开机时设备实际状态为准
    if need > 0:
        run.status = R_CLEANING_PENDING
    else:
        run.status = R_AWAIT_ACCEPT
    batch.status = B_IN_PROGRESS
    machine.state = "BUSY"
    log_event(db, actor, "RUN_START", f"批 {batch.code} 开机核实通过，需清机 {need} 分钟")
    db.flush()
    return run


def device_start_cleaning(db: Session, run: MachineRun, actor: str) -> MachineRun:
    if run.status != R_CLEANING_PENDING:
        raise HTTPException(409, f"当前状态 {run.status} 不能开始清机")
    run.status = R_CLEANING
    run.cleaning_started_sim = sim_now(db)
    log_event(db, actor, "CLEANING_START", f"运行 #{run.id} 开始清机")
    db.flush()
    return run


def device_confirm_cleaning(db: Session, run: MachineRun, actor: str) -> MachineRun:
    if run.status != R_CLEANING:
        raise HTTPException(409, "不在清机中，无法确认清机完成")
    now = sim_now(db)
    started = run.cleaning_started_sim
    elapsed = now - started if started is not None else 0.0
    if elapsed < run.planned_cleaning_minutes:
        raise HTTPException(
            409, f"清机时长不足：已 {elapsed:.0f}/{run.planned_cleaning_minutes} 分钟，设备拒绝确认"
        )
    run.cleaning_done_sim = now
    run.status = R_AWAIT_ACCEPT
    log_event(db, actor, "CLEANING_DONE", f"运行 #{run.id} 清机完成（{run.planned_cleaning_minutes} 分钟）")
    db.flush()
    return run


def device_interrupt_cleaning(db: Session, run: MachineRun, actor: str) -> MachineRun:
    """模拟清机中断：已计时的清机作废，必须重新开始。"""
    if run.status != R_CLEANING:
        raise HTTPException(409, "不在清机中")
    run.status = R_CLEANING_PENDING
    run.cleaning_started_sim = None
    run.cleaning_interruptions += 1
    log_event(db, actor, "CLEANING_INTERRUPT", f"运行 #{run.id} 清机中断（第 {run.cleaning_interruptions} 次），须重新清机")
    db.flush()
    return run


def device_accept(db: Session, run: MachineRun, actor: str) -> MachineRun:
    """设备实际接收装载：此刻衣物才记入机内。"""
    if run.status != R_AWAIT_ACCEPT:
        raise HTTPException(409, f"当前状态 {run.status} 不能接收装载")
    now = sim_now(db)
    run.accept_sim = now
    run.status = R_RUNNING
    for it in db.query(BatchItem).filter_by(batch_id=run.batch_id).all():
        g = db.get(Garment, it.garment_id)
        if g.status != G_BATCHED:
            raise HTTPException(409, f"衣物 {g.tag} 状态异常（{g.status}），接收中止")
        g.status = G_IN_MACHINE
        log_event(db, actor, "GARMENT_IN_MACHINE", f"衣物 {g.tag} 已由设备接收，记入机内",
                  order_id=g.order_id, garment_id=g.id)
    log_event(db, actor, "ACCEPT", f"运行 #{run.id} 设备接收装载，程序开始运行")
    db.flush()
    return run


def _complete_run(db: Session, run: MachineRun, actor: str, receipt_sim: float) -> None:
    run.receipt_sim = receipt_sim
    run.finish_sim = receipt_sim
    run.status = R_DONE
    machine = db.get(Machine, run.machine_id)
    machine.last_program_id = run.batch.program_id
    machine.state = "IDLE"
    run.batch.status = B_DONE
    for it in db.query(BatchItem).filter_by(batch_id=run.batch_id).all():
        g = db.get(Garment, it.garment_id)
        g.status = G_WASHED  # 待质检：结束回执 ≠ 已质检
        log_event(db, actor, "GARMENT_WASHED", f"衣物 {g.tag} 出机待质检",
                  order_id=g.order_id, garment_id=g.id)
    log_event(db, actor, "RUN_DONE", f"运行 #{run.id} 结束回执已登记，批次完成")


def device_finish(db: Session, run: MachineRun, actor: str, lose_receipt: bool = False) -> MachineRun:
    """程序结束。lose_receipt=True 模拟结束回执丢失。"""
    if run.status != R_RUNNING:
        raise HTTPException(409, f"当前状态 {run.status} 不能结束程序")
    now = sim_now(db)
    elapsed = now - run.accept_sim if run.accept_sim is not None else 0.0
    need = run.batch.program.minutes
    if elapsed < need:
        raise HTTPException(409, f"程序运行不足：已 {elapsed:.0f}/{need} 分钟")
    run.run_ended_sim = now
    if lose_receipt:
        run.status = R_AWAIT_RECEIPT
        log_event(db, actor, "RECEIPT_LOST", f"运行 #{run.id} 程序已结束但结束回执丢失，批次滞留机内")
    else:
        _complete_run(db, run, actor, now)
    db.flush()
    return run


def device_resend_receipt(db: Session, run: MachineRun, actor: str) -> MachineRun:
    """回执丢失后请求设备重发。"""
    if run.status != R_AWAIT_RECEIPT:
        raise HTTPException(409, "该运行不缺回执")
    _complete_run(db, run, actor, sim_now(db))
    log_event(db, actor, "RECEIPT_RESENT", f"运行 #{run.id} 结束回执已重发登记")
    db.flush()
    return run
