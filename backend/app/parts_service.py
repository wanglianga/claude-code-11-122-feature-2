"""可拆部件 / 整衣齐套领域逻辑。

核心规则（与题面一一对应）：
- 可拆部件与父衣分开处理；取衣时顾客拿回原来那一套，不做外观相近的替换。
- 每次拆卸给部件独立身份 + 父衣引用；父衣上的空缺成为“待装配项”。
- 附件处理完成不直接让整衣可交：父衣必须先洗护达标，且全部附件已按原件装回（或顾客授权替换），才算齐套。
- 一件可拆附件可能走另一条工艺（独立工位/独立袋）。
- 工位交接两种方式：
  * 逐部件扫码：各件一好就走，交接次数多；
  * 封签袋：同目的附件装袋并有逐件明细，外部一次交袋，少扫码但要等袋内齐备；
    临时取件须登记开袋并作废封签，旧封签扫码作废。
- 装回须核：父衣、连接位置、实际已处理状态；同型号两个腰带也不得默认互换。
- 授权替换须顾客明确接受并保留原件处置。
- 父衣先洗完、附件仍在外 → 只能显示“待齐套”；顾客部分取衣不得无提示拿走缺件父衣。
- 拆卸/重装失败记录实际已做部分；取消不等于自动回装。
- 恢复应用后仍能从持久状态指出下一位负责人员。
"""
from sqlalchemy.orm import Session

from .models import (
    G_AWAITING_SET, G_DELIVERED, G_PENDING_CUSTOMER, G_READY_PICKUP, G_WASHED,
    Garment, GarmentPart,
    P_ASSEMBLED, P_DECLARED, P_DETACHED, P_MISSING, P_OUT, P_PROCESSED, P_REPLACED,
    P_RETURNED, part_next_responsible,
)

# 已离开父衣、尚未装回的中间状态
OPEN_PART_STATES = (P_DETACHED, P_OUT, P_PROCESSED, P_RETURNED, P_MISSING)
# 视为“已了结”的部件状态（装回或经授权替换）
RESOLVED_PART_STATES = (P_ASSEMBLED, P_REPLACED)
# 父衣自身的洗护达标状态（可进入齐套复验的候选）
GARMENT_READY_STATES = (G_READY_PICKUP, G_AWAITING_SET, G_WASHED)


def parts_of(db: Session, garment_id: int) -> list[GarmentPart]:
    return (
        db.query(GarmentPart)
        .filter_by(parent_garment_id=garment_id)
        .order_by(GarmentPart.id)
        .all()
    )


def has_open_parts(db: Session, garment_id: int) -> bool:
    """父衣仍存在未了结的可拆部件（缺席 = 待装配项）。"""
    return (
        db.query(GarmentPart)
        .filter(
            GarmentPart.parent_garment_id == garment_id,
            GarmentPart.status.in_(OPEN_PART_STATES),
        )
        .count()
        > 0
    )


def missing_or_unresolved(db: Session, garment_id: int) -> list[GarmentPart]:
    return (
        db.query(GarmentPart)
        .filter(
            GarmentPart.parent_garment_id == garment_id,
            GarmentPart.status.notin_(RESOLVED_PART_STATES),
        )
        .order_by(GarmentPart.id)
        .all()
    )


def is_complete_set(db: Session, garment: Garment) -> bool:
    """整衣是否齐套：父衣达标 + 全部可拆部件已装回或经授权替换。"""
    if garment.status in (G_DELIVERED,):
        return True
    if garment.status not in GARMENT_READY_STATES:
        return False
    return not missing_or_unresolved(db, garment.id)


def completeness(db: Session, garment: Garment) -> dict:
    """齐套复验快照。"""
    parts = parts_of(db, garment.id)
    unresolved = [p for p in parts if p.status not in RESOLVED_PART_STATES]
    ready_parent = garment.status in GARMENT_READY_STATES
    complete = ready_parent and not unresolved
    return {
        "garment_id": garment.id,
        "garment_tag": garment.tag,
        "garment_status": garment.status,
        "parent_ready": ready_parent,
        "total_parts": len(parts),
        "assembled_parts": len([p for p in parts if p.status == P_ASSEMBLED]),
        "replaced_parts": len([p for p in parts if p.status == P_REPLACED]),
        "open_parts": [
            {
                "id": p.id, "tag": p.tag, "kind": p.kind, "position": p.position,
                "status": p.status, "next_responsible": part_next_responsible(p.status),
            }
            for p in unresolved
        ],
        "complete": complete,
        # 可交付：父衣达标且齐套；缺件时明确为“待齐套”而非可交付
        "deliverable": complete,
        "blocked_reason": (
            None if complete
            else ("父衣尚未洗护达标" if not ready_parent
                  else f"缺 {len(unresolved)} 件可拆部件未装回（待齐套）")
        ),
    }


def next_responsible(db: Session, garment: Garment) -> str:
    """恢复应用后仍可推导的“下一位负责人员/岗位”。"""
    if garment.status == G_DELIVERED:
        return "无：已交付顾客"
    parts = parts_of(db, garment.id)
    unresolved = [p for p in parts if p.status not in RESOLVED_PART_STATES]
    if unresolved:
        # 按部件状态优先级：遗失最需人工 → 在外 → 返店待装 → 待分派
        order = {P_MISSING: 0, P_OUT: 1, P_PROCESSED: 2, P_RETURNED: 3, P_DETACHED: 4}
        p = sorted(unresolved, key=lambda x: order.get(x.status, 9))[0]
        return part_next_responsible(p.status)
    if garment.status == G_AWAITING_SET:
        return "质检/取衣员：全部部件已装回，执行齐套复验"
    if garment.status == G_READY_PICKUP:
        return "取衣员：齐套且达标，可交付"
    if garment.status == G_PENDING_CUSTOMER:
        return "顾客：决定瑕疵件是否接受/返工"
    if garment.status == G_WASHED:
        return "质检员：待质检"
    return "门店：按父衣当前状态处理"


def handoff_comparison() -> dict:
    """题面数字实验：三件去同一工位的附件分别第 0/2/4 分钟完成。
    比较“三次逐件及时移交”与“第 4 分钟一次封袋交接”的最早件等待与去向。
    纯计算，用于演示与测试对照。"""
    completions = [0.0, 2.0, 4.0]   # 三件部件完成时刻（虚拟分钟）
    part_ids = ["P1", "P2", "P3"]

    # 逐部件：每件一好就走，逐件扫码交接（3 次交接、3 次扫码）
    per_part = []
    per_handoffs = 0
    per_scans = 0
    for pid, t in zip(part_ids, completions):
        per_part.append({"part": pid, "done_at": t, "handoff_at": t})
        per_handoffs += 1     # 逐件各交一次
        per_scans += 1        # 逐件各扫一次
    per_first_wait = min(x["handoff_at"] for x in per_part) - min(completions)  # 最早件即走

    # 封袋：必须等袋内齐备（最晚一件第 4 分钟）才一次交袋
    bag_seal_at = max(completions)
    bag_handoffs = 1
    bag_scans = 1             # 外部只扫袋签一次（袋内逐件明细在清单上）
    bag_part_wait = {pid: bag_seal_at - t for pid, t in zip(part_ids, completions)}

    return {
        "completions": {pid: t for pid, t in zip(part_ids, completions)},
        "per_part": {
            "mode": "PER_PART",
            "handoffs": per_handoffs,
            "scans": per_scans,
            "earliest_part_wait": per_first_wait,        # 最早件无需等待
            "parts": per_part,
            "note": "三件各一好即逐件扫码移交：最早件立即走，但需 3 次交接/3 次扫码。",
        },
        "bag": {
            "mode": "BAG",
            "handoffs": bag_handoffs,
            "scans": bag_scans,
            "seal_at": bag_seal_at,
            "earliest_part_wait": bag_seal_at - min(completions),  # 最早件被迫等到袋齐
            "part_wait": bag_part_wait,
            "note": "封袋须等袋内齐备（第 4 分钟）才一次交袋：少扫码，但最早件等待最长。",
        },
        "conclusion": (
            "逐件移交：最早件等待 0 分钟、共 3 次交接/3 次扫码；"
            "封袋交接：最早件等待 4 分钟、共 1 次交接/1 次扫码。"
            "袋号只是周转容器，绝不能当成父衣号使用。"
        ),
    }


PART_STATE_LABELS = {
    P_DECLARED: "已声明（在父衣上）",
    P_DETACHED: "已拆卸（待分派工位）",
    P_OUT: "外工位/袋中（在外）",
    P_PROCESSED: "外工位已完成（袋内待返店）",
    P_RETURNED: "已返店（待装回）",
    P_ASSEMBLED: "已装回",
    P_MISSING: "遗失（待顾客决定）",
    P_REPLACED: "已授权替换",
}
