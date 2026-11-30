from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    G_AWAITING_SET, G_DELIVERED, G_READY_PICKUP, Garment, Order, Pickup, PickupItem,
    TransferBag, User,
)
from ..parts_service import missing_or_unresolved
from ..serialize import garment_dict, order_summary

router = APIRouter(prefix="/api/pickups", tags=["pickups"])


def pickup_dict(db: Session, p: Pickup) -> dict:
    items = db.query(PickupItem).filter_by(pickup_id=p.id).all()
    delivered = [db.get(Garment, it.garment_id) for it in items]
    remaining = (
        db.query(Garment)
        .filter_by(order_id=p.order_id, status=G_READY_PICKUP)
        .order_by(Garment.id)
        .all()
    )
    # 缺件父衣：待齐套、不可交付，取衣页须显式提示而非静默不可扫
    awaiting = (
        db.query(Garment)
        .filter_by(order_id=p.order_id, status=G_AWAITING_SET)
        .order_by(Garment.id)
        .all()
    )
    return {
        "id": p.id,
        "order_id": p.order_id,
        "order_code": db.get(Order, p.order_id).code,
        "clerk": p.clerk,
        "status": p.status,
        "created_sim": p.created_sim,
        "delivered": [
            {"id": g.id, "tag": g.tag, "description": g.description}
            for g in delivered
        ],
        "remaining_ready": [
            {"id": g.id, "tag": g.tag, "description": g.description}
            for g in remaining
        ],
        "awaiting_set": [
            {
                "id": g.id, "tag": g.tag, "description": g.description,
                "open_parts": [
                    {"tag": x.tag, "kind": x.kind, "position": x.position, "status": x.status}
                    for x in missing_or_unresolved(db, g.id)
                ],
            }
            for g in awaiting
        ],
    }


class PickupCreate(BaseModel):
    order_id: int


@router.post("")
def create_pickup(
    body: PickupCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("CLERK")),
):
    order = db.get(Order, body.order_id)
    if not order:
        raise HTTPException(404, "订单不存在")
    p = Pickup(order_id=order.id, clerk=user.name, created_sim=sim_now(db))
    db.add(p)
    db.flush()
    log_event(db, user.name, "PICKUP_OPEN", f"为订单 {order.code} 开启取衣", order_id=order.id)
    db.commit()
    return pickup_dict(db, p)


@router.get("/{pickup_id}")
def get_pickup(pickup_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    p = db.get(Pickup, pickup_id)
    if not p:
        raise HTTPException(404, "取衣单不存在")
    return pickup_dict(db, p)


def _deliver_one(db: Session, p: Pickup, g: Garment, actor: str) -> None:
    """扫描交付一件。并发安全：条件更新 + pickup_items.garment_id 唯一约束。"""
    if g.order_id != p.order_id:
        raise HTTPException(400, f"衣物 {g.tag} 不属于本订单")
    # 缺件父衣不得无提示拿走：状态为待齐套时给出明确原因，绝不静默交付
    if g.status == G_AWAITING_SET:
        open_parts = missing_or_unresolved(db, g.id)
        detail = "、".join(f"{x.tag}({x.kind}·{x.position})" for x in open_parts) or "部件未齐套"
        raise HTTPException(
            409,
            f"衣物 {g.tag} 为待齐套，缺可拆部件：{detail}。须全部装回或经顾客授权替换后才能交付",
        )
    now = sim_now(db)
    result = db.execute(
        update(Garment)
        .where(Garment.id == g.id, Garment.status == G_READY_PICKUP)
        .values(status=G_DELIVERED, delivered_pickup_id=p.id)
    )
    if result.rowcount == 0:
        db.rollback()
        raise HTTPException(409, f"衣物 {g.tag} 已被交付或当前不可交付（可能另一人正在交付同一件）")
    db.add(PickupItem(pickup_id=p.id, garment_id=g.id, delivered_sim=now))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"衣物 {g.tag} 已被其他取衣单交付")
    log_event(db, actor, "GARMENT_DELIVER",
              f"衣物 {g.tag} 扫描交付（取衣单 #{p.id}）", order_id=p.order_id, garment_id=g.id)
    # 订单完成只由“无未完成责任”推导，不能人工掩盖少件
    order = db.get(Order, p.order_id)
    outstanding = (
        db.query(Garment)
        .filter(Garment.order_id == order.id, Garment.status.notin_(["DELIVERED", "WITHDRAWN"]))
        .count()
    )
    if outstanding == 0 and order.status != "COMPLETED":
        order.status = "COMPLETED"
        log_event(db, actor, "ORDER_COMPLETE", f"订单 {order.code} 全部衣物已交付/撤件，订单完成",
                  order_id=order.id)


class ScanIn(BaseModel):
    tag: str


@router.post("/{pickup_id}/scan")
def scan(
    pickup_id: int,
    body: ScanIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("CLERK")),
):
    p = db.get(Pickup, pickup_id)
    if not p or p.status != "OPEN":
        raise HTTPException(404, "取衣单不存在或已关闭")
    scanned = body.tag.strip()
    # 袋号不是父衣号：误把周转袋号当父衣号扫描必须拒绝并提示按父衣标签核对
    if scanned.upper().startswith("BAG-") or db.query(TransferBag).filter_by(code=scanned).count():
        raise HTTPException(409, f"{scanned} 是周转袋号，不是父衣号；请按父衣标签核对后扫码交付")
    g = db.query(Garment).filter_by(tag=scanned).first()
    if not g:
        raise HTTPException(404, f"标签 {scanned} 不存在")
    _deliver_one(db, p, g, user.name)
    db.commit()
    return pickup_dict(db, p)


@router.post("/{pickup_id}/scan-all")
def scan_all(
    pickup_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("CLERK")),
):
    """顾客一次领全部已就绪衣物。"""
    p = db.get(Pickup, pickup_id)
    if not p or p.status != "OPEN":
        raise HTTPException(404, "取衣单不存在或已关闭")
    ready = (
        db.query(Garment)
        .filter_by(order_id=p.order_id, status=G_READY_PICKUP)
        .order_by(Garment.id)
        .all()
    )
    if not ready:
        raise HTTPException(400, "没有可交付的衣物")
    for g in ready:
        _deliver_one(db, p, g, user.name)
    db.commit()
    return pickup_dict(db, p)


@router.post("/{pickup_id}/close")
def close_pickup(
    pickup_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("CLERK")),
):
    p = db.get(Pickup, pickup_id)
    if not p or p.status != "OPEN":
        raise HTTPException(404, "取衣单不存在或已关闭")
    p.status = "CLOSED"
    p.closed_sim = sim_now(db)
    remaining = (
        db.query(Garment)
        .filter(Garment.order_id == p.order_id, Garment.status.notin_(["DELIVERED", "WITHDRAWN"]))
        .count()
    )
    log_event(db, user.name, "PICKUP_CLOSE",
              f"取衣单 #{p.id} 关闭；订单仍有 {remaining} 件未完成，责任仍在门店",
              order_id=p.order_id)
    db.commit()
    return pickup_dict(db, p)


@router.get("/by-order/{order_id}")
def pickups_by_order(order_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    pickups = db.query(Pickup).filter_by(order_id=order_id).order_by(Pickup.id.desc()).all()
    return [pickup_dict(db, p) for p in pickups]
