from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    B_CANCELLED, B_DRAFT, B_READY,
    Batch, BatchItem,
    G_APPROVED, G_BATCHED, Garment, GarmentPart, P_DECLARED, Program, User,
)

router = APIRouter(prefix="/api/batches", tags=["batches"])


def batch_dict(db: Session, b: Batch) -> dict:
    items = db.query(BatchItem).filter_by(batch_id=b.id).all()
    garments = [db.get(Garment, it.garment_id) for it in items]
    return {
        "id": b.id,
        "code": b.code,
        "program": {"id": b.program.id, "name": b.program.name, "minutes": b.program.minutes},
        "status": b.status,
        "ready_at_sim": b.ready_at_sim,
        "ready_seq": b.ready_seq,
        "deadline_sim": b.deadline_sim,
        "note": b.note,
        "items": [
            {"id": g.id, "tag": g.tag, "description": g.description, "status": g.status}
            for g in garments
        ],
    }


@router.get("")
def list_batches(db: Session = Depends(get_db), _: User = Depends(current_user)):
    batches = db.query(Batch).order_by(Batch.id.desc()).all()
    return [batch_dict(db, b) for b in batches]


class BatchCreate(BaseModel):
    program_id: int
    deadline_sim: float
    note: str = ""


@router.post("")
def create_batch(
    body: BatchCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    program = db.get(Program, body.program_id)
    if not program:
        raise HTTPException(404, "程序不存在")
    n = db.query(Batch).count() + 1
    code = f"BAT-{n:03d}"
    while db.query(Batch).filter_by(code=code).count():
        n += 1
        code = f"BAT-{n:03d}"
    b = Batch(
        code=code, program_id=program.id, deadline_sim=body.deadline_sim,
        note=body.note, created_sim=sim_now(db),
    )
    db.add(b)
    db.flush()
    log_event(db, user.name, "BATCH_CREATE",
              f"创建洗衣批 {code}（程序 {program.name}，承诺 T+{body.deadline_sim:.0f} 前完成）")
    db.commit()
    return batch_dict(db, b)


class ItemsIn(BaseModel):
    garment_ids: list[int]


@router.post("/{batch_id}/items")
def add_items(
    batch_id: int,
    body: ItemsIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    b = db.get(Batch, batch_id)
    if not b or b.status != B_DRAFT:
        raise HTTPException(409, "只有草稿批可以调整成员（批次就绪后成员与程序固定）")
    for gid in body.garment_ids:
        g = db.get(Garment, gid)
        if not g:
            raise HTTPException(404, f"衣物 #{gid} 不存在")
        if g.status == G_BATCHED:
            raise HTTPException(409, f"衣物 {g.tag} 已被其他批次占用")
        if g.status != G_APPROVED:
            raise HTTPException(409, f"衣物 {g.tag} 状态为 {g.status}，须先经顾客批准程序")
        if g.approved_program_id != b.program_id:
            raise HTTPException(409, f"衣物 {g.tag} 批准程序与批次程序不一致")
        # 可拆部件须先与顾客确认并拆下（附件与父衣分开处理）
        pending_detach = (
            db.query(GarmentPart)
            .filter_by(parent_garment_id=g.id, status=P_DECLARED)
            .count()
        )
        if pending_detach:
            raise HTTPException(
                409, f"衣物 {g.tag} 有 {pending_detach} 件可拆部件尚未拆下，"
                     f"须先与顾客确认并拆卸后父衣才能上机")
        db.add(BatchItem(batch_id=b.id, garment_id=g.id))
        g.status = G_BATCHED
        log_event(db, user.name, "BATCH_ADD", f"衣物 {g.tag} 编入批次 {b.code}",
                  order_id=g.order_id, garment_id=g.id)
    db.commit()
    return batch_dict(db, b)


@router.delete("/{batch_id}/items/{garment_id}")
def remove_item(
    batch_id: int,
    garment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    b = db.get(Batch, batch_id)
    if not b or b.status != B_DRAFT:
        raise HTTPException(409, "只有草稿批可以调整成员")
    it = db.query(BatchItem).filter_by(batch_id=batch_id, garment_id=garment_id).first()
    if not it:
        raise HTTPException(404, "该衣物不在此批次")
    g = db.get(Garment, garment_id)
    db.delete(it)
    g.status = G_APPROVED
    log_event(db, user.name, "BATCH_REMOVE", f"衣物 {g.tag} 移出批次 {b.code}",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return batch_dict(db, b)


@router.post("/{batch_id}/ready")
def mark_ready(
    batch_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    """批次就绪：成员与程序自此固定，本系统不自动合并洗衣批。"""
    b = db.get(Batch, batch_id)
    if not b or b.status != B_DRAFT:
        raise HTTPException(409, "只有草稿批可以标记就绪")
    items = db.query(BatchItem).filter_by(batch_id=b.id).all()
    if not items:
        raise HTTPException(400, "空批次不能就绪")
    for it in items:
        g = db.get(Garment, it.garment_id)
        if g.status != G_BATCHED or g.approved_program_id != b.program_id:
            raise HTTPException(409, f"衣物 {g.tag} 未满足就绪条件（须已批准且程序一致）")
    max_seq = db.query(Batch).filter(Batch.ready_seq.isnot(None)).count()
    b.status = B_READY
    b.ready_at_sim = sim_now(db)
    b.ready_seq = max_seq + 1
    log_event(db, user.name, "BATCH_READY", f"批次 {b.code} 就绪（{len(items)} 件），成员与程序固定")
    db.commit()
    return batch_dict(db, b)


@router.post("/{batch_id}/cancel")
def cancel_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR")),
):
    b = db.get(Batch, batch_id)
    if not b or b.status != B_DRAFT:
        raise HTTPException(409, "只有草稿批可以取消")
    for it in db.query(BatchItem).filter_by(batch_id=b.id).all():
        g = db.get(Garment, it.garment_id)
        g.status = G_APPROVED
        db.delete(it)
    b.status = B_CANCELLED
    log_event(db, user.name, "BATCH_CANCEL", f"批次 {b.code} 取消，衣物释放回待洗区")
    db.commit()
    return batch_dict(db, b)
