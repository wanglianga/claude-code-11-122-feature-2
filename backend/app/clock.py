"""虚拟时钟：全部业务时间以“虚拟分钟”计（T+分钟），通过 /api/sim/tick 推进。
时间只累计程序运行与清机，装卸与确认视为即时。"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import SimClock


def sim_now(db: Session) -> float:
    clock = db.get(SimClock, 1)
    if clock is None:
        clock = SimClock(id=1, now=0.0)
        db.add(clock)
        db.flush()
    return clock.now


def tick(db: Session, minutes: float) -> float:
    if minutes <= 0 or minutes > 600:
        raise HTTPException(status_code=400, detail="推进分钟数需在 (0, 600] 之间")
    clock = db.get(SimClock, 1)
    if clock is None:
        clock = SimClock(id=1, now=0.0)
        db.add(clock)
        db.flush()
    clock.now += minutes
    db.flush()
    return clock.now
