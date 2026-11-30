import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..config import UPLOAD_DIR
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    G_APPROVED, G_RECEIVED, Garment, Program, ProgramChange, User,
)
from ..serialize import garment_dict

router = APIRouter(prefix="/api", tags=["garments"])


@router.get("/garments/{garment_id}")
def get_garment(garment_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    return garment_dict(db, g)


@router.post("/garments/{garment_id}/photo")
def upload_photo(
    garment_id: int,
    file: UploadFile,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    ext = os.path.splitext(file.filename or "")[1].lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"):
        raise HTTPException(400, "仅支持常见图片格式")
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    name = f"garment-{garment_id}-{uuid.uuid4().hex[:8]}{ext}"
    with open(os.path.join(UPLOAD_DIR, name), "wb") as f:
        f.write(file.file.read())
    g.photo_path = name
    log_event(db, user.name, "PHOTO_UPLOAD", f"衣物 {g.tag} 上传外观照片",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return garment_dict(db, g)


class ProgramPatch(BaseModel):
    program_id: int


@router.patch("/garments/{garment_id}/program")
def patch_program(
    garment_id: int,
    body: ProgramPatch,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    """批准前可调整建议程序；一旦顾客批准，任何改动必须走程序变更并重新确认。"""
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    if not db.get(Program, body.program_id):
        raise HTTPException(404, "程序不存在")
    if g.approved_program_id is not None:
        raise HTTPException(409, "程序已经顾客批准，不能直接改动；请发起“程序变更”并经顾客再次确认")
    if g.status != G_RECEIVED:
        raise HTTPException(409, f"当前状态 {g.status} 不允许调整程序")
    g.proposed_program_id = body.program_id
    log_event(db, user.name, "PROGRAM_PROPOSE", f"衣物 {g.tag} 建议程序调整",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return garment_dict(db, g)


class ApproveIn(BaseModel):
    customer_name: str


@router.post("/garments/{garment_id}/approve")
def approve_program(
    garment_id: int,
    body: ApproveIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    if g.approved_program_id is not None:
        raise HTTPException(409, "该衣物程序已批准")
    if g.proposed_program_id is None:
        raise HTTPException(400, "请先为衣物选择建议程序")
    if g.status != G_RECEIVED:
        raise HTTPException(409, f"当前状态 {g.status} 不能批准")
    g.approved_program_id = g.proposed_program_id
    g.approved_by = body.customer_name
    g.approved_sim = sim_now(db)
    g.status = G_APPROVED
    program = db.get(Program, g.approved_program_id)
    log_event(db, user.name, "PROGRAM_APPROVE",
              f"顾客 {body.customer_name} 批准衣物 {g.tag} 程序：{program.name}",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return garment_dict(db, g)


class ProgramChangeIn(BaseModel):
    new_program_id: int
    reason: str = ""


@router.post("/garments/{garment_id}/program-changes")
def create_program_change(
    garment_id: int,
    body: ProgramChangeIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    g = db.get(Garment, garment_id)
    if not g:
        raise HTTPException(404, "衣物不存在")
    if g.approved_program_id is None:
        raise HTTPException(400, "程序尚未批准，直接调整建议程序即可")
    if g.status not in (G_APPROVED,):
        raise HTTPException(409, f"衣物状态为 {g.status}（已入批或上机），不能变更程序")
    if not db.get(Program, body.new_program_id):
        raise HTTPException(404, "程序不存在")
    if db.query(ProgramChange).filter_by(garment_id=g.id, status="PENDING").count():
        raise HTTPException(409, "已有待确认的程序变更")
    pc = ProgramChange(
        garment_id=g.id, old_program_id=g.approved_program_id,
        new_program_id=body.new_program_id, reason=body.reason,
        created_by=user.name, created_sim=sim_now(db),
    )
    db.add(pc)
    db.flush()
    log_event(db, user.name, "PROGRAM_CHANGE_REQUEST",
              f"衣物 {g.tag} 程序变更申请 #{pc.id}，待顾客确认",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return {"id": pc.id, "status": pc.status}


@router.get("/program-changes")
def list_program_changes(db: Session = Depends(get_db), _: User = Depends(current_user)):
    changes = db.query(ProgramChange).order_by(ProgramChange.id.desc()).all()
    out = []
    for c in changes:
        g = db.get(Garment, c.garment_id)
        old = db.get(Program, c.old_program_id)
        new = db.get(Program, c.new_program_id)
        out.append({
            "id": c.id, "garment_id": g.id, "tag": g.tag, "order_id": g.order_id,
            "old_program": old.name, "new_program": new.name, "reason": c.reason,
            "status": c.status, "created_by": c.created_by, "created_sim": c.created_sim,
        })
    return out


class ProgramChangeConfirmIn(BaseModel):
    customer_name: str


@router.post("/program-changes/{change_id}/confirm")
def confirm_program_change(
    change_id: int,
    body: ProgramChangeConfirmIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    pc = db.get(ProgramChange, change_id)
    if not pc or pc.status != "PENDING":
        raise HTTPException(404, "程序变更不存在或已处理")
    g = pc.garment
    if g.status != G_APPROVED:
        raise HTTPException(409, f"衣物当前状态 {g.status}，不能应用程序变更")
    g.approved_program_id = pc.new_program_id
    g.proposed_program_id = pc.new_program_id
    g.approved_by = body.customer_name
    g.approved_sim = sim_now(db)
    pc.status = "CONFIRMED"
    pc.confirmed_by = body.customer_name
    pc.confirmed_sim = sim_now(db)
    new = db.get(Program, pc.new_program_id)
    log_event(db, user.name, "PROGRAM_CHANGE_CONFIRM",
              f"顾客 {body.customer_name} 确认衣物 {g.tag} 程序变更为 {new.name}",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return {"id": pc.id, "status": pc.status}


@router.post("/program-changes/{change_id}/reject")
def reject_program_change(
    change_id: int,
    body: ProgramChangeConfirmIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    pc = db.get(ProgramChange, change_id)
    if not pc or pc.status != "PENDING":
        raise HTTPException(404, "程序变更不存在或已处理")
    pc.status = "REJECTED"
    pc.confirmed_by = body.customer_name
    pc.confirmed_sim = sim_now(db)
    log_event(db, user.name, "PROGRAM_CHANGE_REJECT",
              f"顾客拒绝衣物 {pc.garment.tag} 的程序变更 #{pc.id}",
              order_id=pc.garment.order_id, garment_id=pc.garment_id)
    db.commit()
    return {"id": pc.id, "status": pc.status}
