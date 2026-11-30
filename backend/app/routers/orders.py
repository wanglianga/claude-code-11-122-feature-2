import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    Customer, G_RECEIVED, G_WITHDRAWN, Garment, Order, OrderChange, User,
)
from ..serialize import garment_dict, order_detail, order_summary

router = APIRouter(prefix="/api", tags=["orders"])


def _next_order_code(db: Session) -> str:
    n = db.query(Order).count() + 1
    code = f"XD-{n:04d}"
    while db.query(Order).filter_by(code=code).count():
        n += 1
        code = f"XD-{n:04d}"
    return code


class OrderCreate(BaseModel):
    customer_name: str
    customer_phone: str


@router.post("/orders")
def create_order(
    body: OrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    customer = db.query(Customer).filter_by(phone=body.customer_phone).first()
    if not customer:
        customer = Customer(name=body.customer_name, phone=body.customer_phone)
        db.add(customer)
        db.flush()
    order = Order(code=_next_order_code(db), customer_id=customer.id, created_sim=sim_now(db))
    db.add(order)
    db.flush()
    log_event(db, user.name, "ORDER_CREATE", f"创建订单 {order.code}（顾客 {customer.name}）", order_id=order.id)
    db.commit()
    return order_summary(db, order)


@router.get("/orders")
def list_orders(db: Session = Depends(get_db), _: User = Depends(current_user)):
    orders = db.query(Order).order_by(Order.id.desc()).all()
    return [order_summary(db, o) for o in orders]


@router.get("/orders/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "订单不存在")
    return order_detail(db, order)


class GarmentIn(BaseModel):
    tag: str
    description: str = ""
    fabric: str = ""
    color: str = ""
    damage_notes: str = ""
    stain_estimate: str = ""
    proposed_program_id: int | None = None


def _create_garment(db: Session, order: Order, body: GarmentIn, actor: str) -> Garment:
    tag = body.tag.strip()
    if not tag:
        raise HTTPException(400, "标签不能为空")
    if db.query(Garment).filter_by(tag=tag).count():
        raise HTTPException(409, f"标签 {tag} 已存在，每件衣物标签必须唯一")
    g = Garment(
        tag=tag,
        order_id=order.id,
        description=body.description,
        fabric=body.fabric,
        color=body.color,
        damage_notes=body.damage_notes,
        stain_estimate=body.stain_estimate,  # 预估效果，不构成保证
        proposed_program_id=body.proposed_program_id,
        status=G_RECEIVED,
        created_sim=sim_now(db),
    )
    db.add(g)
    db.flush()
    log_event(db, actor, "GARMENT_RECEIVE", f"收衣 {tag}（{body.description or '未描述'}）",
              order_id=order.id, garment_id=g.id)
    return g


@router.post("/orders/{order_id}/garments")
def add_garment(
    order_id: int,
    body: GarmentIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "订单不存在")
    if order.intake_count is not None:
        raise HTTPException(409, "收衣数量已经顾客确认固定，新增件须走“新增件变更”并经双方确认")
    g = _create_garment(db, order, body, user.name)
    db.commit()
    return garment_dict(db, g)


class ConfirmCountIn(BaseModel):
    customer_name: str


@router.post("/orders/{order_id}/confirm-count")
def confirm_count(
    order_id: int,
    body: ConfirmCountIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "订单不存在")
    if order.intake_count is not None:
        raise HTTPException(409, "数量已确认过，不能重复确认")
    count = db.query(Garment).filter_by(order_id=order.id).count()
    if count == 0:
        raise HTTPException(400, "订单内没有衣物，不能确认数量")
    order.intake_count = count
    order.count_confirmed_by = body.customer_name
    order.count_confirmed_sim = sim_now(db)
    order.status = "CONFIRMED"
    log_event(db, user.name, "COUNT_CONFIRM",
              f"顾客 {body.customer_name} 确认收衣数量 {count} 件，数量固定", order_id=order.id)
    db.commit()
    return order_summary(db, order)


class ChangeIn(BaseModel):
    type: str  # ADD / REMOVE
    garments: list[GarmentIn] = []   # ADD 用
    garment_ids: list[int] = []      # REMOVE 用


@router.post("/orders/{order_id}/changes")
def create_change(
    order_id: int,
    body: ChangeIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    """数量确认后的新增件/撤件申请：只登记申请，须顾客确认后才生效。"""
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "订单不存在")
    if order.intake_count is None:
        raise HTTPException(409, "数量尚未确认，直接收衣即可，无需变更")
    if body.type == "ADD":
        if not body.garments:
            raise HTTPException(400, "新增件需提供衣物信息")
        for spec in body.garments:
            if db.query(Garment).filter_by(tag=spec.tag.strip()).count():
                raise HTTPException(409, f"标签 {spec.tag} 已存在")
        payload = {"garments": [g.model_dump() for g in body.garments]}
    elif body.type == "REMOVE":
        if not body.garment_ids:
            raise HTTPException(400, "撤件需指定衣物")
        for gid in body.garment_ids:
            g = db.get(Garment, gid)
            if not g or g.order_id != order.id:
                raise HTTPException(400, f"衣物 #{gid} 不属于本订单")
            if g.status in ("IN_MACHINE", "DELIVERED", "WASHED", "READY_PICKUP", "PENDING_CUSTOMER"):
                raise HTTPException(409, f"衣物 {g.tag} 状态为 {g.status}，不能撤件")
            if g.status == "BATCHED":
                raise HTTPException(409, f"衣物 {g.tag} 已入批，请先从批次中移除")
        payload = {"garment_ids": body.garment_ids}
    else:
        raise HTTPException(400, "变更类型须为 ADD 或 REMOVE")
    change = OrderChange(
        order_id=order.id, type=body.type, payload=json.dumps(payload, ensure_ascii=False),
        created_by=user.name, created_sim=sim_now(db),
    )
    db.add(change)
    db.flush()
    log_event(db, user.name, f"CHANGE_{body.type}_REQUEST",
              f"发起{'新增件' if body.type == 'ADD' else '撤件'}变更申请 #{change.id}，待顾客确认",
              order_id=order.id)
    db.commit()
    return {"id": change.id, "status": change.status}


@router.get("/changes")
def list_changes(db: Session = Depends(get_db), _: User = Depends(current_user)):
    changes = db.query(OrderChange).order_by(OrderChange.id.desc()).all()
    out = []
    for c in changes:
        order = db.get(Order, c.order_id)
        payload = json.loads(c.payload)
        if c.type == "REMOVE":
            payload["garments"] = [
                {"id": g.id, "tag": g.tag, "description": g.description}
                for g in db.query(Garment).filter(Garment.id.in_(payload.get("garment_ids", [])))
            ]
        out.append({
            "id": c.id, "order_id": c.order_id, "order_code": order.code,
            "type": c.type, "status": c.status, "payload": payload,
            "created_by": c.created_by, "created_sim": c.created_sim,
            "confirmed_by": c.confirmed_by, "confirmed_sim": c.confirmed_sim,
        })
    return out


class ChangeConfirmIn(BaseModel):
    customer_name: str


@router.post("/changes/{change_id}/confirm")
def confirm_change(
    change_id: int,
    body: ChangeConfirmIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    change = db.get(OrderChange, change_id)
    if not change or change.status != "PENDING":
        raise HTTPException(404, "变更申请不存在或已处理")
    order = db.get(Order, change.order_id)
    payload = json.loads(change.payload)
    if change.type == "ADD":
        for spec in payload["garments"]:
            _create_garment(db, order, GarmentIn(**spec), user.name)
        order.intake_count += len(payload["garments"])
    else:
        for gid in payload["garment_ids"]:
            g = db.get(Garment, gid)
            if g.status in ("IN_MACHINE", "DELIVERED"):
                raise HTTPException(409, f"衣物 {g.tag} 当前状态不允许撤件")
            g.status = G_WITHDRAWN
            log_event(db, user.name, "GARMENT_WITHDRAW",
                      f"衣物 {g.tag} 经双方确认撤件", order_id=order.id, garment_id=g.id)
        order.intake_count -= len(payload["garment_ids"])
    change.status = "CONFIRMED"
    change.confirmed_by = body.customer_name
    change.confirmed_sim = sim_now(db)
    log_event(db, user.name, f"CHANGE_{change.type}_CONFIRM",
              f"顾客 {body.customer_name} 确认变更 #{change.id}，数量调整为 {order.intake_count}",
              order_id=order.id)
    db.commit()
    return {"id": change.id, "status": change.status, "intake_count": order.intake_count}


@router.post("/changes/{change_id}/reject")
def reject_change(
    change_id: int,
    body: ChangeConfirmIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    change = db.get(OrderChange, change_id)
    if not change or change.status != "PENDING":
        raise HTTPException(404, "变更申请不存在或已处理")
    change.status = "REJECTED"
    change.confirmed_by = body.customer_name
    change.confirmed_sim = sim_now(db)
    log_event(db, user.name, "CHANGE_REJECT", f"顾客 {body.customer_name} 拒绝变更 #{change.id}",
              order_id=change.order_id)
    db.commit()
    return {"id": change.id, "status": change.status}
