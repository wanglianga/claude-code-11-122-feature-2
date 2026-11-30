from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import machine_service as ms
from ..clock import sim_now, tick
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    B_READY, Batch, Machine, MachineRun, Program, R_DONE, R_PLANNED, User,
)
from ..scheduler import schedule
from ..serialize import run_dict

router = APIRouter(prefix="/api", tags=["machine"])


def _machine(db: Session, machine_id: int) -> Machine:
    m = db.get(Machine, machine_id)
    if not m:
        raise HTTPException(404, "设备不存在")
    return m


def _run(db: Session, run_id: int) -> MachineRun:
    r = db.get(MachineRun, run_id)
    if not r:
        raise HTTPException(404, "运行不存在")
    return r


class TickIn(BaseModel):
    minutes: float


@router.post("/sim/tick")
def sim_tick(
    body: TickIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    now = tick(db, body.minutes)
    db.commit()
    return {"sim_now": now}


@router.get("/sim/now")
def sim_get(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return {"sim_now": sim_now(db)}


@router.get("/machines/{machine_id}/state")
def machine_state(machine_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    m = _machine(db, machine_id)
    runs = (
        db.query(MachineRun)
        .filter_by(machine_id=machine_id)
        .order_by(MachineRun.seq)
        .all()
    )
    last_program = db.get(Program, m.last_program_id) if m.last_program_id else None
    return {
        "machine": {
            "id": m.id, "name": m.name, "state": m.state,
            "last_program": last_program and last_program.name,
        },
        "sim_now": sim_now(db),
        "runs": [run_dict(db, r) for r in runs],
    }


@router.get("/machines/{machine_id}/schedule/preview")
def schedule_preview(
    machine_id: int,
    criterion: str,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    m = _machine(db, machine_id)
    ready = db.query(Batch).filter_by(status=B_READY).all()
    try:
        entries = schedule(db, m, ready, criterion, sim_now(db))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {
        "criterion": criterion,
        "sim_now": sim_now(db),
        "entries": [
            {
                "batch_id": e["batch"].id,
                "batch_code": e["batch"].code,
                "program": e["batch"].program.name,
                "ready_at_sim": e["batch"].ready_at_sim,
                "deadline_sim": e["batch"].deadline_sim,
                "cleaning_minutes": e["cleaning_minutes"],
                "planned_start": e["planned_start"],
                "planned_run_start": e["planned_run_start"],
                "planned_finish": e["planned_finish"],
                "wait": e["wait"],
                "late": e["late"],
            }
            for e in entries
        ],
        "total_cleaning": sum(e["cleaning_minutes"] for e in entries),
        "total_wait": sum(e["wait"] for e in entries),
        "feasible": all(not e["late"] for e in entries),
    }


class CommitIn(BaseModel):
    criterion: str


@router.post("/machines/{machine_id}/schedule/commit")
def schedule_commit(
    machine_id: int,
    body: CommitIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    m = _machine(db, machine_id)
    try:
        runs = ms.commit_schedule(db, m, body.criterion, user.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.commit()
    return [run_dict(db, r) for r in runs]


@router.post("/machines/{machine_id}/runs/start-next")
def start_next(
    machine_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    m = _machine(db, machine_id)
    run = ms.start_next_run(db, m, user.name)
    db.commit()
    return run_dict(db, run)


# ---------- 本地设备模拟端 ----------

@router.post("/runs/{run_id}/device/start-cleaning")
def dev_start_cleaning(run_id: int, db: Session = Depends(get_db),
                       user: User = Depends(require_roles("OPERATOR"))):
    run = ms.device_start_cleaning(db, _run(db, run_id), user.name)
    db.commit()
    return run_dict(db, run)


@router.post("/runs/{run_id}/device/confirm-cleaning")
def dev_confirm_cleaning(run_id: int, db: Session = Depends(get_db),
                         user: User = Depends(require_roles("OPERATOR"))):
    run = ms.device_confirm_cleaning(db, _run(db, run_id), user.name)
    db.commit()
    return run_dict(db, run)


@router.post("/runs/{run_id}/device/interrupt-cleaning")
def dev_interrupt_cleaning(run_id: int, db: Session = Depends(get_db),
                           user: User = Depends(require_roles("OPERATOR"))):
    run = ms.device_interrupt_cleaning(db, _run(db, run_id), user.name)
    db.commit()
    return run_dict(db, run)


@router.post("/runs/{run_id}/device/accept")
def dev_accept(run_id: int, db: Session = Depends(get_db),
               user: User = Depends(require_roles("OPERATOR"))):
    run = ms.device_accept(db, _run(db, run_id), user.name)
    db.commit()
    return run_dict(db, run)


class FinishIn(BaseModel):
    lose_receipt: bool = False


@router.post("/runs/{run_id}/device/finish")
def dev_finish(run_id: int, body: FinishIn, db: Session = Depends(get_db),
               user: User = Depends(require_roles("OPERATOR"))):
    run = ms.device_finish(db, _run(db, run_id), user.name, lose_receipt=body.lose_receipt)
    db.commit()
    return run_dict(db, run)


@router.post("/runs/{run_id}/device/resend-receipt")
def dev_resend(run_id: int, db: Session = Depends(get_db),
               user: User = Depends(require_roles("OPERATOR"))):
    run = ms.device_resend_receipt(db, _run(db, run_id), user.name)
    db.commit()
    return run_dict(db, run)
