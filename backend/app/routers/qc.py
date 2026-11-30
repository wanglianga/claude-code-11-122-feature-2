from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    BatchItem, G_APPROVED, G_PENDING_CUSTOMER, G_READY_PICKUP, G_WASHED,
    Garment, MachineRun, QCRecord,
    QC_DELIVERABLE, QC_PENDING, QC_REWORK, User,
)
from ..serialize import garment_dict

router = APIRouter(prefix="/api", tags=["qc"])


@router.get("/qc/pending")
def qc_pending(db: Session = Depends(get_db), _: User = Depends(current_user)):
    """待质检：已出机（结束回执已登记）但尚未质检的衣物。"""
    garments = db.query(Garment).filter_by(status=G_WASHED).order_by(Garment.id).all()
    return [garment_dict(db, g) for g in garments]


@router.get("/qc/pending-customer")
def qc_pending_customer(db: Session = Depends(get_db), _: User = Depends(current_user)):
    garments = db.query(Garment).filter_by(status=G_PENDING_CUSTOMER).order_by(Garment.id).all()
    return [garment_dict(db, g) for g in garments]


class QCIn(BaseModel):
    result: str  # DELIVERABLE / REWORK / PENDING_CUSTOMER
    note: str = ""


@router.post("/garments/{garment_id}/qc")
def record_qc(
    garment_id: int,
    body: QCIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("QC")),
):
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    if g.status != G_WASHED:
        raise HTTPException(409, f"衣物状态为 {g.status}，只有已出机（回执已登记）的衣物才能质检")
    if body.result not in (QC_DELIVERABLE, QC_REWORK, QC_PENDING):
        raise HTTPException(400, "质检结果须为 DELIVERABLE / REWORK / PENDING_CUSTOMER")
    run = (
        db.query(MachineRun)
        .join(BatchItem, BatchItem.batch_id == MachineRun.batch_id)
        .filter(BatchItem.garment_id == g.id)
        .order_by(MachineRun.id.desc())
        .first()
    )
    rec = QCRecord(
        garment_id=g.id, run_id=run.id if run else None,
        result=body.result, note=body.note,
        inspector=user.name, created_sim=sim_now(db),
    )
    db.add(rec)
    if body.result == QC_DELIVERABLE:
        g.status = G_READY_PICKUP
    elif body.result == QC_REWORK:
        g.status = G_APPROVED  # 返工：回到待入批，重新洗护
        g.rework_count += 1
    else:
        g.status = G_PENDING_CUSTOMER
    log_event(db, user.name, "QC_RECORD",
              f"衣物 {g.tag} 质检：{body.result}（{body.note or '无备注'}）",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return garment_dict(db, g)


class DecisionIn(BaseModel):
    decision: str  # ACCEPT / REWORK
    customer_name: str


@router.post("/garments/{garment_id}/customer-decision")
def customer_decision(
    garment_id: int,
    body: DecisionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("QC", "INTAKE")),
):
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    if g.status != G_PENDING_CUSTOMER:
        raise HTTPException(409, "该衣物不在待顾客决定状态")
    if body.decision == "ACCEPT":
        g.status = G_READY_PICKUP
    elif body.decision == "REWORK":
        g.status = G_APPROVED
        g.rework_count += 1
    else:
        raise HTTPException(400, "决定须为 ACCEPT 或 REWORK")
    log_event(db, user.name, "CUSTOMER_DECISION",
              f"顾客 {body.customer_name} 决定衣物 {g.tag}：{body.decision}",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return garment_dict(db, g)
