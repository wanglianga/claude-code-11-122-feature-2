"""可拆部件 / 整衣齐套 API。

覆盖：收衣时与顾客确认可拆部件、拆卸赋独立身份、分工位流转（逐件 / 封签袋）、
工位完成与返店、装回（核父衣/连接位置/实际处理状态）、同型号不默认互换、
授权替换（顾客明确接受+原件处置）、遗失、混袋与旧封签扫码拒绝、齐套复验、
以及 0/2/4 分钟逐件移交 vs 封袋交接的对照。"""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..db import get_db
from ..deps import current_user, require_roles
from ..events import log_event
from ..models import (
    BAG_AT_STATION, BAG_CLOSED, BAG_OPEN, BAG_OPENED, BAG_RETURNED, BAG_SEALED,
    G_APPROVED, G_AWAITING_SET, G_BATCHED, G_DELIVERED, G_IN_MACHINE, G_PENDING_CUSTOMER,
    G_READY_PICKUP, G_RECEIVED, G_WASHED,
    HANDOFF_BAG, HANDOFF_PER_PART,
    BagItem, Garment, GarmentPart, Order, PartHandoff, TransferBag, User,
    P_ASSEMBLED, P_DECLARED, P_DETACHED, P_MISSING, P_OUT, P_PROCESSED, P_REPLACED, P_RETURNED,
)
from ..parts_service import (
    completeness, handoff_comparison, missing_or_unresolved, next_responsible,
    RESOLVED_PART_STATES,
)
from ..serialize import garment_dict, part_dict

router = APIRouter(prefix="/api", tags=["parts"])

# 允许声明/拆卸父衣的状态：尚未进入洗护主线（或退回到待入批）
_DECLARABLE = (G_RECEIVED, G_APPROVED)


def _garment(db: Session, gid: int) -> Garment:
    g = db.get(Garment, gid)
    if not g:
        raise HTTPException(404, "父衣不存在")
    return g


def _part(db: Session, pid: int) -> GarmentPart:
    p = db.get(GarmentPart, pid)
    if not p:
        raise HTTPException(404, "可拆部件不存在")
    return p


def _bag(db: Session, bid: int) -> TransferBag:
    b = db.get(TransferBag, bid)
    if not b:
        raise HTTPException(404, "周转袋不存在")
    return b


def _unique_part_tag(db: Session, parent_tag: str) -> str:
    n = 1
    while True:
        tag = f"{parent_tag}-P{n:02d}"
        if not db.query(GarmentPart).filter_by(tag=tag).count():
            return tag
        n += 1


# ---------------- 声明（收衣时与顾客确认可拆部件/位置/数量） ----------------

class PartDeclareIn(BaseModel):
    kind: str                 # 类别：腰带/领饰…
    position: str             # 连接位置：左腰/右腰/领口…
    model_code: str = ""      # 型号（同型号也不得默认互换）
    tag: str | None = None    # 可选：指定独立标签，否则自动生成
    customer_name: str        # 与顾客当面确认
    notes: str = ""


@router.post("/garments/{garment_id}/parts")
def declare_part(
    garment_id: int,
    body: PartDeclareIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    g = _garment(db, garment_id)
    if g.status not in _DECLARABLE:
        raise HTTPException(409, f"父衣状态 {g.status} 不允许再声明可拆部件")
    if not body.kind.strip() or not body.position.strip():
        raise HTTPException(400, "须与顾客确认可拆部件类别与连接位置")
    if not body.customer_name.strip():
        raise HTTPException(400, "须登记与顾客当面确认的姓名")
    tag = (body.tag or "").strip() or _unique_part_tag(db, g.tag)
    if db.query(GarmentPart).filter_by(tag=tag).count():
        raise HTTPException(409, f"部件标签 {tag} 已存在（部件独立身份须全店唯一）")
    # 同一父衣同一连接位置只应有一个可拆部件
    dup = (
        db.query(GarmentPart)
        .filter_by(parent_garment_id=g.id, position=body.position.strip())
        .filter(GarmentPart.status != P_REPLACED)
        .count()
    )
    if dup:
        raise HTTPException(409, f"父衣 {g.tag} 在位置“{body.position}”已有可拆部件登记")
    p = GarmentPart(
        parent_garment_id=g.id, tag=tag, kind=body.kind.strip(),
        position=body.position.strip(), model_code=body.model_code.strip(),
        confirmed_by=body.customer_name, confirmed_sim=sim_now(db),
        notes=body.notes, status=P_DECLARED, created_sim=sim_now(db),
    )
    db.add(p)
    db.flush()
    log_event(db, user.name, "PART_DECLARE",
              f"父衣 {g.tag} 与顾客 {body.customer_name} 确认可拆部件 {tag}"
              f"（{p.kind}·{p.position}·型号 {p.model_code or '未标'}）",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return part_dict(p)


# ---------------- 拆卸（给独立身份+父衣引用；父衣空缺成为待装配项） ----------------

class FailureIn(BaseModel):
    failed: bool = False
    note: str = ""     # 失败时记录“实际已做部分”


@router.post("/parts/{part_id}/detach")
def detach_part(
    part_id: int,
    body: FailureIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    p = _part(db, part_id)
    if p.status != P_DECLARED:
        raise HTTPException(409, f"部件当前状态 {p.status}，只有已确认未拆下的部件才能拆卸")
    body = body or FailureIn()
    now = sim_now(db)
    if body.failed:
        # 拆卸失败：记录实际做到哪一步，状态不变，绝不自动视为已拆下
        log_event(db, user.name, "PART_DETACH_FAILED",
                  f"部件 {p.tag} 拆卸失败（实际已做：{body.note or '未记录'}），仍留在父衣",
                  order_id=p.parent_garment_id and db.get(Garment, p.parent_garment_id).order_id,
                  garment_id=p.parent_garment_id)
        db.commit()
        out = part_dict(p)
        out["failed"] = True
        return out
    p.status = P_DETACHED
    p.detached_sim = now
    g = db.get(Garment, p.parent_garment_id)
    log_event(db, user.name, "PART_DETACH",
              f"部件 {p.tag}（{p.kind}·{p.position}）已从父衣 {g.tag} 拆下，父衣空缺成为待装配项",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return part_dict(p)


# ---------------- 逐部件工位交接（各件一好就走，交接次数多） ----------------

class HandoffIn(BaseModel):
    to_station: str
    note: str = ""


@router.post("/parts/{part_id}/handoff")
def handoff_part(
    part_id: int,
    body: HandoffIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    p = _part(db, part_id)
    if p.status not in (P_DETACHED, P_RETURNED):
        raise HTTPException(409, f"部件状态 {p.status} 不能逐件移交（须为已拆卸待分派）")
    if not body.to_station.strip():
        raise HTTPException(400, "须指定目的工位")
    now = sim_now(db)
    from_station = p.station or "店内"
    p.status = P_OUT
    p.station = body.to_station.strip()
    p.out_sim = now
    p.handoff_mode = HANDOFF_PER_PART
    db.add(PartHandoff(
        part_id=p.id, mode=HANDOFF_PER_PART, from_station=from_station,
        to_station=p.station, scan_count=1, sim=now, actor=user.name, note=body.note,
    ))
    g = db.get(Garment, p.parent_garment_id)
    log_event(db, user.name, "PART_HANDOFF_PER_PART",
              f"部件 {p.tag} 逐件扫码移交至工位 {p.station}",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return part_dict(p)


# ---------------- 封签周转袋（同目的附件一次交袋，少扫码但要等齐备） ----------------

class BagCreateIn(BaseModel):
    station: str
    note: str = ""


@router.post("/bags")
def create_bag(
    body: BagCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    if not body.station.strip():
        raise HTTPException(400, "须指定袋的目的工位")
    n = db.query(TransferBag).count() + 1
    code = f"BAG-{n:04d}"
    while db.query(TransferBag).filter_by(code=code).count():
        n += 1
        code = f"BAG-{n:04d}"
    bag = TransferBag(
        code=code, station=body.station.strip(), status=BAG_OPEN,
        created_by=user.name, created_sim=sim_now(db), note=body.note,
    )
    db.add(bag)
    db.flush()
    log_event(db, user.name, "BAG_CREATE", f"创建封签袋 {code}（目的工位 {bag.station}）")
    db.commit()
    return _bag_dict(db, bag)


def _bag_dict(db: Session, bag: TransferBag) -> dict:
    items = db.query(BagItem).filter_by(bag_id=bag.id).all()
    parts = [db.get(GarmentPart, it.part_id) for it in items]
    return {
        "id": bag.id,
        "code": bag.code,
        "station": bag.station,
        "status": bag.status,
        "seal_serial": bag.seal_serial,
        "seal_generation": bag.seal_generation,
        "sealed_by": bag.sealed_by,
        "sealed_sim": bag.sealed_sim,
        "reopen_count": bag.reopen_count,
        "last_opened_by": bag.last_opened_by,
        "last_opened_sim": bag.last_opened_sim,
        "created_by": bag.created_by,
        "created_sim": bag.created_sim,
        "note": bag.note,
        "items": [part_dict(p) for p in parts if p],
        "item_count": len(parts),
        "all_processed": all(p and p.status in (P_PROCESSED, P_RETURNED, P_ASSEMBLED, P_REPLACED)
                             for p in parts) if parts else False,
        # 袋号属于周转容器体系，永远不是父衣号
        "warning": "袋号不是父衣号：交付/追踪须按父衣标签核对，严禁以袋号代替父衣号。",
    }


class BagItemIn(BaseModel):
    part_id: int
    note: str = ""


@router.post("/bags/{bag_id}/items")
def add_bag_item(
    bag_id: int,
    body: BagItemIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    bag = _bag(db, bag_id)
    if bag.status not in (BAG_OPEN, BAG_OPENED):
        raise HTTPException(409, f"袋状态 {bag.status}，只有未封签/已开袋可装入部件")
    p = _part(db, body.part_id)
    if p.status != P_DETACHED:
        raise HTTPException(409, f"部件 {p.tag} 状态 {p.status}，须为已拆卸待分派")
    if p.bag_id and p.bag_id != bag.id:
        raise HTTPException(409, f"部件 {p.tag} 已在其他袋中")
    if db.query(BagItem).filter_by(bag_id=bag.id, part_id=p.id).count():
        raise HTTPException(409, f"部件 {p.tag} 已在本袋明细中")
    db.add(BagItem(bag_id=bag.id, part_id=p.id, added_sim=sim_now(db), note=body.note))
    p.bag_id = bag.id
    p.station = bag.station
    g = db.get(Garment, p.parent_garment_id)
    log_event(db, user.name, "BAG_ADD_ITEM",
              f"部件 {p.tag} 装入封签袋 {bag.code}（目的工位 {bag.station}，逐件明细登记）",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return _bag_dict(db, bag)


@router.post("/bags/{bag_id}/seal")
def seal_bag(
    bag_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    bag = _bag(db, bag_id)
    if bag.status not in (BAG_OPEN, BAG_OPENED):
        raise HTTPException(409, f"袋状态 {bag.status} 不能封签")
    if not db.query(BagItem).filter_by(bag_id=bag.id).count():
        raise HTTPException(400, "空袋不能封签")
    now = sim_now(db)
    bag.seal_generation += 1
    bag.seal_serial = f"{bag.code}-G{bag.seal_generation}-{uuid.uuid4().hex[:6].upper()}"
    bag.status = BAG_SEALED
    bag.sealed_by = user.name
    bag.sealed_sim = now
    log_event(db, user.name, "BAG_SEAL",
              f"封签袋 {bag.code} 封签，封签号 {bag.seal_serial}（第 {bag.seal_generation} 代）")
    db.commit()
    return _bag_dict(db, bag)


@router.post("/bags/{bag_id}/handoff")
def handoff_bag(
    bag_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    """外部一次交袋：整袋一次扫码交接（相比逐件分支少扫码）。"""
    bag = _bag(db, bag_id)
    if bag.status != BAG_SEALED:
        raise HTTPException(409, f"袋状态 {bag.status}，须已封签才能整袋交接")
    now = sim_now(db)
    items = db.query(BagItem).filter_by(bag_id=bag.id).all()
    for it in items:
        p = db.get(GarmentPart, it.part_id)
        if p.status != P_DETACHED:
            raise HTTPException(409, f"袋内部件 {p.tag} 状态 {p.status} 异常，整袋交接中止")
        p.status = P_OUT
        p.out_sim = now
        p.handoff_mode = HANDOFF_BAG
    bag.status = BAG_AT_STATION
    db.add(PartHandoff(
        bag_id=bag.id, mode=HANDOFF_BAG, from_station="店内",
        to_station=bag.station, scan_count=1, sim=now, actor=user.name,
        note=f"整袋交接，袋内 {len(items)} 件",
    ))
    log_event(db, user.name, "BAG_HANDOFF",
              f"封签袋 {bag.code} 整袋一次交至工位 {bag.station}（袋内 {len(items)} 件，仅扫袋签 1 次）")
    db.commit()
    return _bag_dict(db, bag)


class SealScanIn(BaseModel):
    seal_serial: str


@router.post("/bags/{bag_id}/scan-seal")
def scan_seal(
    bag_id: int,
    body: SealScanIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    """扫码整袋交接。袋被拆开后旧封签必须作废，旧签扫码一律拒绝。"""
    bag = _bag(db, bag_id)
    if bag.status in (BAG_OPENED, BAG_OPEN) and not bag.seal_serial:
        raise HTTPException(
            409, f"封签袋 {bag.code} 已被拆开，原封签已作废；旧封签扫码无效，须逐件核对后重新封签")
    if not bag.seal_serial:
        raise HTTPException(409, f"封签袋 {bag.code} 尚未有效封签")
    if body.seal_serial.strip() != bag.seal_serial:
        raise HTTPException(409, f"封签号不匹配或已作废（当前有效封签为 {bag.seal_serial}）")
    log_event(db, user.name, "BAG_SCAN_SEAL",
              f"封签袋 {bag.code} 有效封签 {bag.seal_serial} 扫码通过（第 {bag.seal_generation} 代）")
    db.commit()
    return {"ok": True, "bag_code": bag.code, "seal_serial": bag.seal_serial,
            "seal_generation": bag.seal_generation}


class ReopenIn(BaseModel):
    reason: str = ""


@router.post("/bags/{bag_id}/reopen")
def reopen_bag(
    bag_id: int,
    body: ReopenIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    """临时取一件：须先登记开袋并作废当前封签。"""
    bag = _bag(db, bag_id)
    if bag.status not in (BAG_SEALED, BAG_AT_STATION):
        raise HTTPException(409, f"袋状态 {bag.status} 不能开袋")
    old = bag.seal_serial
    bag.seal_serial = None            # 作废当前封签
    bag.status = BAG_OPENED
    bag.reopen_count += 1
    bag.last_opened_by = user.name
    bag.last_opened_sim = sim_now(db)
    log_event(db, user.name, "BAG_REOPEN",
              f"封签袋 {bag.code} 登记开袋（第 {bag.reopen_count} 次），原封签 {old} 作废；"
              f"原因：{body.reason or '临时取件'}")
    db.commit()
    return _bag_dict(db, bag)


class BagRemoveIn(BaseModel):
    part_id: int
    note: str = ""


@router.post("/bags/{bag_id}/remove-item")
def remove_bag_item(
    bag_id: int,
    body: BagRemoveIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    bag = _bag(db, bag_id)
    if bag.status != BAG_OPENED:
        raise HTTPException(409, "临时取件须先登记开袋作废封签")
    it = db.query(BagItem).filter_by(bag_id=bag.id, part_id=body.part_id).first()
    if not it:
        raise HTTPException(404, "该部件不在本袋")
    p = db.get(GarmentPart, body.part_id)
    p.bag_id = None
    # 已在外工位的部件取出后仍在工位（OUT），未交接的回到待分派（DETACHED）
    if p.status not in (P_OUT, P_PROCESSED):
        p.status = P_DETACHED
    it.removed_sim = sim_now(db)
    it.note = (it.note or "") + f"；临时取出：{body.note}"
    g = db.get(Garment, p.parent_garment_id)
    log_event(db, user.name, "BAG_TEMP_EXTRACT",
              f"从封签袋 {bag.code} 临时取出部件 {p.tag}（登记开袋、封签作废）",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return _bag_dict(db, bag)


@router.post("/bags/{bag_id}/return")
def return_bag(
    bag_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    """整袋返店：只把已实际处理完毕的部件记为返店；未齐备者留在外，不默认返店。"""
    bag = _bag(db, bag_id)
    if bag.status not in (BAG_AT_STATION, BAG_OPENED, BAG_SEALED):
        raise HTTPException(409, f"袋状态 {bag.status} 不能返店")
    now = sim_now(db)
    items = db.query(BagItem).filter_by(bag_id=bag.id).all()
    returned, not_ready = [], []
    for it in items:
        p = db.get(GarmentPart, it.part_id)
        if p is None or p.bag_id != bag.id:
            continue
        if p.status == P_PROCESSED:
            p.status = P_RETURNED
            p.returned_sim = now
            returned.append(p.tag)
        elif p.status == P_OUT:
            not_ready.append(p.tag)  # 未处理完，不默认返店
    bag.status = BAG_RETURNED
    log_event(db, user.name, "BAG_RETURN",
              f"封签袋 {bag.code} 返店清点：返店 {len(returned)} 件，"
              f"未齐备留外 {len(not_ready)} 件（{'、'.join(not_ready) or '无'}）")
    db.commit()
    out = _bag_dict(db, bag)
    out["returned_parts"] = returned
    out["not_ready_parts"] = not_ready
    return out


@router.post("/bags/{bag_id}/close")
def close_bag(
    bag_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    bag = _bag(db, bag_id)
    bag.status = BAG_CLOSED
    log_event(db, user.name, "BAG_CLOSE", f"封签袋 {bag.code} 结束")
    db.commit()
    return _bag_dict(db, bag)


@router.get("/bags")
def list_bags(db: Session = Depends(get_db), _: User = Depends(current_user)):
    bags = db.query(TransferBag).order_by(TransferBag.id.desc()).all()
    return [_bag_dict(db, b) for b in bags]


@router.get("/bags/{bag_id}")
def get_bag(bag_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    return _bag_dict(db, _bag(db, bag_id))


# ---------------- 工位完成（外工位）；返店 ----------------

class ProcessIn(BaseModel):
    note: str = ""


@router.post("/parts/{part_id}/process")
def process_part(
    part_id: int,
    body: ProcessIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR", "INTAKE")),
):
    p = _part(db, part_id)
    if p.status != P_OUT:
        raise HTTPException(409, f"部件状态 {p.status}，只有在外工位的部件才能登记完成")
    body = body or ProcessIn()
    p.status = P_PROCESSED
    p.processed_sim = sim_now(db)
    if body.note:
        p.notes = (p.notes + "；" if p.notes else "") + f"工位完成：{body.note}"
    g = db.get(Garment, p.parent_garment_id)
    log_event(db, user.name, "PART_PROCESSED",
              f"部件 {p.tag} 在外工位 {p.station} 处理完成（工艺独立于父衣）",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return part_dict(p)


@router.post("/parts/{part_id}/return")
def return_part(
    part_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR", "INTAKE")),
):
    p = _part(db, part_id)
    if p.status != P_PROCESSED:
        raise HTTPException(409, f"部件状态 {p.status}，须已实际处理完成才能返店待装")
    if p.bag_id:
        it = db.query(BagItem).filter_by(bag_id=p.bag_id, part_id=p.id).first()
        if it and it.removed_sim is None:
            raise HTTPException(409, f"部件 {p.tag} 仍在封签袋中，请走整袋返店或先登记开袋取出")
    p.status = P_RETURNED
    p.returned_sim = sim_now(db)
    g = db.get(Garment, p.parent_garment_id)
    log_event(db, user.name, "PART_RETURNED", f"部件 {p.tag} 已返店待装回父衣",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return part_dict(p)


# ---------------- 装回（核父衣 / 连接位置 / 实际已处理状态） ----------------

class AssembleIn(BaseModel):
    parent_garment_id: int
    position: str
    failed: bool = False
    note: str = ""


@router.post("/parts/{part_id}/assemble")
def assemble_part(
    part_id: int,
    body: AssembleIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    p = _part(db, part_id)
    body.note = body.note or ""
    g = _parent_or_404(db, p)
    if body.failed:
        # 重装失败：记录实际已做部分，状态不变——取消/失败不等于自动回装
        log_event(db, user.name, "PART_ASSEMBLE_FAILED",
                  f"部件 {p.tag} 装回父衣 {g.tag} 失败（实际已做：{body.note or '未记录'}），"
                  f"仍未装回", order_id=g.order_id, garment_id=g.id)
        db.commit()
        out = part_dict(p)
        out["failed"] = True
        return out
    # ① 核父衣
    if body.parent_garment_id != p.parent_garment_id:
        raise HTTPException(409, f"父衣不符：部件 {p.tag} 属于父衣 #{p.parent_garment_id}，"
                                 f"不能装到 #{body.parent_garment_id}")
    # ② 核连接位置（同型号也不得默认互换）
    if body.position.strip() != p.position:
        raise HTTPException(409, f"连接位置不符：部件 {p.tag} 记录位置为“{p.position}”，"
                                 f"不能装到“{body.position}”；同型号也不得默认互换")
    # ③ 核实际已处理状态
    if p.status != P_RETURNED:
        raise HTTPException(409, f"部件状态 {p.status}，须已实际处理完毕并返店才能装回")
    p.status = P_ASSEMBLED
    p.assembled_sim = sim_now(db)
    log_event(db, user.name, "PART_ASSEMBLE",
              f"部件 {p.tag} 经核对父衣/连接位置/处理状态后装回父衣 {g.tag}",
              order_id=g.order_id, garment_id=g.id)
    _maybe_promote_parent(db, g, user.name)
    db.commit()
    return part_dict(p)


def _parent_or_404(db: Session, p: GarmentPart) -> Garment:
    g = db.get(Garment, p.parent_garment_id)
    if not g:
        raise HTTPException(404, "父衣不存在")
    return g


def _maybe_promote_parent(db: Session, g: Garment, actor: str) -> None:
    """父衣已达标且全部附件装回/授权替换 → 由“待齐套”转为可取。"""
    if g.status != G_AWAITING_SET:
        return
    db.flush()  # autoflush 关闭：先落库本次部件状态变更，再做齐套判定
    if not missing_or_unresolved(db, g.id):
        g.status = G_READY_PICKUP
        log_event(db, actor, "SET_COMPLETE",
                  f"父衣 {g.tag} 全部可拆部件已装回/授权替换，齐套复验通过，转为可取",
                  order_id=g.order_id, garment_id=g.id)


# ---------------- 遗失 / 授权替换 ----------------

class MissingIn(BaseModel):
    note: str = ""


@router.post("/parts/{part_id}/mark-missing")
def mark_missing(
    part_id: int,
    body: MissingIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR", "QC")),
):
    p = _part(db, part_id)
    if p.status in RESOLVED_PART_STATES:
        raise HTTPException(409, f"部件状态 {p.status} 已了结，不能标记遗失")
    body = body or MissingIn()
    p.status = P_MISSING
    if body.note:
        p.notes = (p.notes + "；" if p.notes else "") + f"遗失：{body.note}"
    g = _parent_or_404(db, p)
    log_event(db, user.name, "PART_MISSING",
              f"部件 {p.tag} 登记遗失（{body.note or '无备注'}）；父衣 {g.tag} 不得齐套，需顾客决定",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    return part_dict(p)


class ReplaceIn(BaseModel):
    customer_name: str           # 顾客明确接受
    original_disposition: str    # 保留原件处置方式
    reason: str = ""


@router.post("/parts/{part_id}/authorize-replace")
def authorize_replace(
    part_id: int,
    body: ReplaceIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE")),
):
    """授权替换：只有遗失等无法按原件装回时，经顾客明确接受并保留原件处置方可同型号替代。
    这是同型号也能替换的唯一合法入口，普通装配绝不默认互换。"""
    p = _part(db, part_id)
    if p.status in RESOLVED_PART_STATES:
        raise HTTPException(409, f"部件状态 {p.status} 已了结")
    if not body.customer_name.strip():
        raise HTTPException(400, "授权替换须顾客明确接受（登记姓名）")
    if not body.original_disposition.strip():
        raise HTTPException(400, "授权替换须保留原件处置记录")
    now = sim_now(db)
    p.status = P_REPLACED
    p.replaced = True
    p.authorized_by = body.customer_name
    p.authorized_sim = now
    p.original_disposition = body.original_disposition.strip()
    p.assembled_sim = now
    g = _parent_or_404(db, p)
    log_event(db, user.name, "PART_AUTHORIZE_REPLACE",
              f"部件 {p.tag} 经顾客 {body.customer_name} 明确接受以同型号替代"
              f"（原因：{body.reason or '遗失'}；原件处置：{p.original_disposition}）",
              order_id=g.order_id, garment_id=g.id)
    _maybe_promote_parent(db, g, user.name)
    db.commit()
    return part_dict(p)


# ---------------- 齐套复验 / 总览 / 对照 ----------------

@router.get("/garments/{garment_id}/completeness")
def garment_completeness(
    garment_id: int, db: Session = Depends(get_db), _: User = Depends(current_user),
):
    g = _garment(db, garment_id)
    data = completeness(db, g)
    data["next_responsible"] = next_responsible(db, g)
    data["parts"] = [part_dict(p) for p in
                     db.query(GarmentPart).filter_by(parent_garment_id=g.id).order_by(GarmentPart.id)]
    return data


@router.post("/garments/{garment_id}/set-check")
def set_check(
    garment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("QC", "INTAKE", "OPERATOR")),
):
    """齐套复验：核父衣达标 + 全部部件装回/授权替换，通过则转为可取。"""
    g = _garment(db, garment_id)
    if g.status not in (G_AWAITING_SET, G_READY_PICKUP):
        raise HTTPException(409, f"父衣状态 {g.status}，不在待齐套/可取阶段，无需复验")
    before = g.status
    _maybe_promote_parent(db, g, user.name)
    log_event(db, user.name, "SET_CHECK",
              f"父衣 {g.tag} 齐套复验：{before} → {g.status}",
              order_id=g.order_id, garment_id=g.id)
    db.commit()
    data = completeness(db, g)
    data["next_responsible"] = next_responsible(db, g)
    return data


@router.get("/parts")
def list_parts(
    db: Session = Depends(get_db), _: User = Depends(current_user),
    status: str | None = None, parent_garment_id: int | None = None,
):
    q = db.query(GarmentPart)
    if status:
        q = q.filter(GarmentPart.status == status)
    if parent_garment_id:
        q = q.filter(GarmentPart.parent_garment_id == parent_garment_id)
    parts = q.order_by(GarmentPart.id).all()
    out = []
    for p in parts:
        g = db.get(Garment, p.parent_garment_id)
        d = part_dict(p)
        d["parent_garment_tag"] = g.tag if g else None
        d["parent_order_id"] = g.order_id if g else None
        out.append(d)
    return out


@router.get("/parts/handoff-comparison")
def handoff_compare(_: User = Depends(current_user)):
    """0/2/4 分钟三件附件：逐件及时移交 vs 第 4 分钟一次封袋交接。"""
    return handoff_comparison()


@router.get("/parts/{part_id}")
def get_part(part_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    p = _part(db, part_id)
    d = part_dict(p)
    g = db.get(Garment, p.parent_garment_id)
    d["parent_garment"] = g and {"id": g.id, "tag": g.tag, "status": g.status, "order_id": g.order_id}
    return d