"""数据模型。所有“时间”字段（*_sim）均为虚拟时钟分钟数（T+分钟），
真实墙钟时间仅用于审计（created_at）。"""
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, Integer, String, Text, Float, ForeignKey, DateTime, UniqueConstraint
)
from sqlalchemy.orm import relationship

from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


# ---------- 角色 ----------
ROLE_ADMIN = "ADMIN"
ROLE_INTAKE = "INTAKE"      # 收衣员
ROLE_OPERATOR = "OPERATOR"  # 机台员
ROLE_QC = "QC"              # 质检员
ROLE_CLERK = "CLERK"        # 取衣员
ALL_ROLES = [ROLE_ADMIN, ROLE_INTAKE, ROLE_OPERATOR, ROLE_QC, ROLE_CLERK]

# ---------- 衣物状态 ----------
G_RECEIVED = "RECEIVED"                # 已收衣（待顾客批准程序）
G_APPROVED = "APPROVED"                # 程序已批准，待入批
G_BATCHED = "BATCHED"                  # 已入批（被该批占用）
G_IN_MACHINE = "IN_MACHINE"            # 设备已实际接收，机内
G_WASHED = "WASHED"                    # 结束回执已登记，待质检（回执≠已质检）
G_READY_PICKUP = "READY_PICKUP"        # 质检可交付，待领取
G_PENDING_CUSTOMER = "PENDING_CUSTOMER"  # 质检存疑，待顾客决定
G_AWAITING_SET = "AWAITING_SET"        # 父衣已达标但可拆部件未齐套，不得交付
G_DELIVERED = "DELIVERED"              # 已交付
G_WITHDRAWN = "WITHDRAWN"              # 已撤件（双方确认）

GARMENT_LOCATION = {
    G_RECEIVED: "门店待办区（待批准程序）",
    G_APPROVED: "门店待洗区",
    G_BATCHED: "门店待洗区（已入批）",
    G_IN_MACHINE: "机内",
    G_WASHED: "待检区",
    G_READY_PICKUP: "可取区",
    G_PENDING_CUSTOMER: "待检区（待顾客决定）",
    G_AWAITING_SET: "可取区 · 待齐套（缺可拆部件，不得交付）",
    G_DELIVERED: "已交顾客",
    G_WITHDRAWN: "已撤件交还",
}

# 订单仍未完成的责任（按衣物状态）
GARMENT_RESPONSIBILITY = {
    G_RECEIVED: "待顾客批准洗护程序",
    G_APPROVED: "待编入洗衣批",
    G_BATCHED: "待上机洗护",
    G_IN_MACHINE: "机内洗护中，门店保管责任",
    G_WASHED: "待质检（结束回执不等于已质检）",
    G_READY_PICKUP: "待顾客领取，门店保管责任",
    G_PENDING_CUSTOMER: "质检存疑，待顾客决定",
    G_AWAITING_SET: "父衣已洗护达标，可拆部件未齐套/未装回，不得交付",
    G_DELIVERED: "已完成交付",
    G_WITHDRAWN: "已撤件（双方确认）",
}

# ---------- 可拆部件（附件）状态 ----------
P_DECLARED = "DECLARED"     # 收衣时与顾客确认，仍在父衣上
P_DETACHED = "DETACHED"     # 已从父衣拆下，在店内待分配工位
P_OUT = "OUT"               # 已出店转运至外工位/在封签袋中在外
P_PROCESSED = "PROCESSED"   # 外工位工艺已完成（袋内，未返店）
P_RETURNED = "RETURNED"     # 已返店、确实处理完毕，待装回父衣
P_ASSEMBLED = "ASSEMBLED"   # 已装回父衣（须核父衣/位置/实际处理状态）
P_MISSING = "MISSING"       # 遗失（父衣不得齐套，除非顾客授权替换）
P_REPLACED = "REPLACED"     # 经顾客明确授权以同型号替代，记录原件处置

PART_LOCATION = {
    P_DECLARED: "父衣上（已与顾客确认，待拆卸）",
    P_DETACHED: "店内 · 可拆部件待分配工位",
    P_OUT: "外工位 / 周转袋（在外）",
    P_PROCESSED: "外工位已完成 · 封签袋内待返店",
    P_RETURNED: "店内 · 已返店待装回父衣",
    P_ASSEMBLED: "已装回父衣",
    P_MISSING: "遗失 · 待顾客决定（补配/授权替换）",
    P_REPLACED: "已授权替换（同型号），原件已按处置记录保留",
}

# 逐部件的下一责任方（恢复应用后仍可从持久状态推导）
def part_next_responsible(status: str) -> str:
    return {
        P_DECLARED: "收衣员：与顾客当面确认后拆卸",
        P_DETACHED: "收衣员/机台员：分配到工位（逐件或封签袋）",
        P_OUT: "外工位：按该附件工艺处理",
        P_PROCESSED: "周转袋押运/收衣员：整袋返店并清点",
        P_RETURNED: "机台员/收衣员：核对父衣、连接位置、实际处理状态后装回",
        P_ASSEMBLED: "无：已装回，等待齐套复验与父衣达标",
        P_MISSING: "店长+顾客：决定补配/授权同型号替换（保留原件处置）",
        P_REPLACED: "无：已授权替换，留档原件处置",
    }.get(status, "未知")

# ---------- 封签周转袋状态 ----------
BAG_OPEN = "OPEN"             # 收集中（未封签）
BAG_SEALED = "SEALED"         # 已封签，待转运
BAG_AT_STATION = "AT_STATION" # 已在外工位（整袋在外，少扫码）
BAG_RETURNED = "RETURNED"     # 已整袋返店
BAG_OPENED = "OPENED"         # 临时开袋：原封签作废，袋内不再视为封签保护
BAG_CLOSED = "CLOSED"         # 已结束

# ---------- 交接方式 ----------
HANDOFF_PER_PART = "PER_PART"  # 逐部件扫码移交（各件一好就走，交接次数多）
HANDOFF_BAG = "BAG"            # 同目的附件封袋一次交接（少扫码，须等袋内齐备）
# ---------- 已关闭 ----------

# ---------- 批次状态 ----------
B_DRAFT = "DRAFT"
B_READY = "READY"
B_QUEUED = "QUEUED"
B_IN_PROGRESS = "IN_PROGRESS"
B_DONE = "DONE"
B_CANCELLED = "CANCELLED"

# ---------- 机台运行状态 ----------
R_PLANNED = "PLANNED"                    # 已排程未启动
R_CLEANING_PENDING = "CLEANING_PENDING"  # 待清机
R_CLEANING = "CLEANING"                  # 清机中
R_AWAIT_ACCEPT = "AWAIT_ACCEPT"          # 待设备接收装载
R_RUNNING = "RUNNING"                    # 程序运行中
R_AWAIT_RECEIPT = "AWAIT_RECEIPT"        # 程序已结束但结束回执缺失
R_DONE = "DONE"

# ---------- 质检结果 ----------
QC_DELIVERABLE = "DELIVERABLE"
QC_REWORK = "REWORK"
QC_PENDING = "PENDING_CUSTOMER"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(64), unique=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    name = Column(String(64), nullable=False)
    role = Column(String(16), nullable=False)


class Customer(Base):
    __tablename__ = "customers"
    id = Column(Integer, primary_key=True)
    name = Column(String(64), nullable=False)
    phone = Column(String(32), unique=True, nullable=False)


class Program(Base):
    """虚构洗护程序，不构成真实化学处理建议。"""
    __tablename__ = "programs"
    id = Column(Integer, primary_key=True)
    code = Column(String(32), unique=True, nullable=False)
    name = Column(String(64), nullable=False)
    minutes = Column(Integer, nullable=False)  # 程序运行时长（虚拟分钟）
    description = Column(String(256), default="")


class CleaningRule(Base):
    """清机表：前一程序 → 后一程序 所需清机分钟数。"""
    __tablename__ = "cleaning_rules"
    id = Column(Integer, primary_key=True)
    from_program_id = Column(Integer, ForeignKey("programs.id"), nullable=False)
    to_program_id = Column(Integer, ForeignKey("programs.id"), nullable=False)
    minutes = Column(Integer, nullable=False)
    __table_args__ = (UniqueConstraint("from_program_id", "to_program_id"),)


class Machine(Base):
    __tablename__ = "machines"
    id = Column(Integer, primary_key=True)
    name = Column(String(64), nullable=False)
    last_program_id = Column(Integer, ForeignKey("programs.id"), nullable=True)  # 初始为空：允许任一程序
    state = Column(String(16), nullable=False, default="IDLE")  # IDLE / BUSY


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    code = Column(String(32), unique=True, nullable=False)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False)
    status = Column(String(16), nullable=False, default="OPEN")  # OPEN/CONFIRMED/COMPLETED
    intake_count = Column(Integer, nullable=True)  # 顾客确认后固定
    count_confirmed_by = Column(String(64), nullable=True)
    count_confirmed_sim = Column(Float, nullable=True)
    created_sim = Column(Float, nullable=False, default=0.0)
    customer = relationship("Customer")


class Garment(Base):
    __tablename__ = "garments"
    id = Column(Integer, primary_key=True)
    tag = Column(String(64), unique=True, nullable=False)  # 每件独立标签，全店唯一
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    description = Column(String(128), nullable=False, default="")
    fabric = Column(String(64), default="")      # 虚构织物
    color = Column(String(32), default="")
    photo_path = Column(String(256), nullable=True)  # 外观照片
    damage_notes = Column(Text, default="")      # 原有破损记录
    stain_estimate = Column(Text, default="")    # 污渍效果预估（非保证）
    proposed_program_id = Column(Integer, ForeignKey("programs.id"), nullable=True)   # 门店建议程序
    approved_program_id = Column(Integer, ForeignKey("programs.id"), nullable=True)   # 顾客批准快照
    approved_by = Column(String(64), nullable=True)
    approved_sim = Column(Float, nullable=True)
    status = Column(String(24), nullable=False, default=G_RECEIVED)
    rework_count = Column(Integer, nullable=False, default=0)
    delivered_pickup_id = Column(Integer, ForeignKey("pickups.id"), nullable=True)
    created_sim = Column(Float, nullable=False, default=0.0)
    order = relationship("Order")
    approved_program = relationship("Program", foreign_keys=[approved_program_id])
    proposed_program = relationship("Program", foreign_keys=[proposed_program_id])


class OrderChange(Base):
    """收衣数量确认后的新增件/撤件，需双方确认，不直接改原清单。"""
    __tablename__ = "order_changes"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    type = Column(String(8), nullable=False)  # ADD / REMOVE
    status = Column(String(16), nullable=False, default="PENDING")  # PENDING/CONFIRMED/REJECTED
    payload = Column(Text, nullable=False, default="[]")  # JSON
    created_by = Column(String(64), nullable=False)
    created_sim = Column(Float, nullable=False, default=0.0)
    confirmed_by = Column(String(64), nullable=True)
    confirmed_sim = Column(Float, nullable=True)
    order = relationship("Order")


class ProgramChange(Base):
    """程序批准后的改动：必须重新经顾客确认。"""
    __tablename__ = "program_changes"
    id = Column(Integer, primary_key=True)
    garment_id = Column(Integer, ForeignKey("garments.id"), nullable=False)
    old_program_id = Column(Integer, ForeignKey("programs.id"), nullable=False)
    new_program_id = Column(Integer, ForeignKey("programs.id"), nullable=False)
    reason = Column(String(256), default="")
    status = Column(String(16), nullable=False, default="PENDING")
    created_by = Column(String(64), nullable=False)
    created_sim = Column(Float, nullable=False, default=0.0)
    confirmed_by = Column(String(64), nullable=True)
    confirmed_sim = Column(Float, nullable=True)
    garment = relationship("Garment")


class Batch(Base):
    """洗衣批：READY 后成员与程序固定，不自动合并。"""
    __tablename__ = "batches"
    id = Column(Integer, primary_key=True)
    code = Column(String(32), unique=True, nullable=False)
    program_id = Column(Integer, ForeignKey("programs.id"), nullable=False)
    status = Column(String(16), nullable=False, default=B_DRAFT)
    ready_at_sim = Column(Float, nullable=True)
    ready_seq = Column(Integer, nullable=True)  # 就绪先后（先到先做依据）
    deadline_sim = Column(Float, nullable=False)  # 承诺最迟完成（虚拟分钟，绝对时刻）
    note = Column(String(256), default="")
    created_sim = Column(Float, nullable=False, default=0.0)
    program = relationship("Program")


class BatchItem(Base):
    __tablename__ = "batch_items"
    id = Column(Integer, primary_key=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False)
    garment_id = Column(Integer, ForeignKey("garments.id"), nullable=False)
    __table_args__ = (UniqueConstraint("batch_id", "garment_id"),)


class MachineRun(Base):
    """一次上机运行：计划时间 + 实际事件时间分列。"""
    __tablename__ = "machine_runs"
    id = Column(Integer, primary_key=True)
    machine_id = Column(Integer, ForeignKey("machines.id"), nullable=False)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False)
    seq = Column(Integer, nullable=False)  # 队列顺序，未完成不能跳到下一批
    planned_cleaning_minutes = Column(Integer, nullable=False, default=0)
    planned_start = Column(Float, nullable=False)   # 计划开始（含清机）
    planned_finish = Column(Float, nullable=False)  # 计划完成
    status = Column(String(20), nullable=False, default=R_PLANNED)
    cleaning_started_sim = Column(Float, nullable=True)
    cleaning_done_sim = Column(Float, nullable=True)
    cleaning_interruptions = Column(Integer, nullable=False, default=0)
    accept_sim = Column(Float, nullable=True)      # 设备实际接收时刻
    run_ended_sim = Column(Float, nullable=True)   # 程序结束时刻
    receipt_sim = Column(Float, nullable=True)     # 结束回执登记时刻
    finish_sim = Column(Float, nullable=True)      # 运行完成（回执登记）
    batch = relationship("Batch")


class QCRecord(Base):
    __tablename__ = "qc_records"
    id = Column(Integer, primary_key=True)
    garment_id = Column(Integer, ForeignKey("garments.id"), nullable=False)
    run_id = Column(Integer, ForeignKey("machine_runs.id"), nullable=True)
    result = Column(String(20), nullable=False)  # DELIVERABLE/REWORK/PENDING_CUSTOMER
    note = Column(String(256), default="")
    inspector = Column(String(64), nullable=False)
    created_sim = Column(Float, nullable=False, default=0.0)


class Pickup(Base):
    __tablename__ = "pickups"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    clerk = Column(String(64), nullable=False)
    status = Column(String(8), nullable=False, default="OPEN")  # OPEN/CLOSED
    created_sim = Column(Float, nullable=False, default=0.0)
    closed_sim = Column(Float, nullable=True)
    order = relationship("Order")


class PickupItem(Base):
    __tablename__ = "pickup_items"
    id = Column(Integer, primary_key=True)
    pickup_id = Column(Integer, ForeignKey("pickups.id"), nullable=False)
    garment_id = Column(Integer, ForeignKey("garments.id"), nullable=False)
    delivered_sim = Column(Float, nullable=False, default=0.0)
    # 一件衣物全系统只能被交付一次：并发交付由该唯一约束兜底
    __table_args__ = (UniqueConstraint("garment_id", name="uq_pickup_items_garment"),)


class SimClock(Base):
    __tablename__ = "sim_clock"
    id = Column(Integer, primary_key=True)
    now = Column(Float, nullable=False, default=0.0)


# ===================== 可拆部件 / 整衣齐套 =====================

class GarmentPart(Base):
    """可拆部件（腰带、领饰等）。每次拆卸赋予独立身份与父衣引用。
    父衣上的空缺成为“待装配项”。部件可单独走另一条工艺。"""
    __tablename__ = "garment_parts"
    id = Column(Integer, primary_key=True)
    parent_garment_id = Column(Integer, ForeignKey("garments.id"), nullable=False)
    tag = Column(String(64), unique=True, nullable=False)  # 部件独立身份（全店唯一）
    kind = Column(String(32), nullable=False, default="")   # 类别：腰带/领饰/袖扣…
    position = Column(String(64), nullable=False, default="")  # 连接位置：左腰/右腰/领口…
    model_code = Column(String(64), default="")             # 型号（同型号也不得默认互换）
    confirmed_by = Column(String(64), nullable=True)        # 收衣时与顾客当面确认该可拆部件
    confirmed_sim = Column(Float, nullable=True)
    status = Column(String(16), nullable=False, default=P_DECLARED)
    station = Column(String(64), nullable=True)             # 当前/目标工位
    bag_id = Column(Integer, ForeignKey("transfer_bags.id"), nullable=True)
    handoff_mode = Column(String(16), nullable=True)        # 最近一次交接方式
    # 时间戳（虚拟分钟）
    detached_sim = Column(Float, nullable=True)
    out_sim = Column(Float, nullable=True)
    processed_sim = Column(Float, nullable=True)
    returned_sim = Column(Float, nullable=True)
    assembled_sim = Column(Float, nullable=True)
    # 授权替换：顾客明确接受 + 保留原件处置
    replaced = Column(Boolean, nullable=False, default=False)
    authorized_by = Column(String(64), nullable=True)
    authorized_sim = Column(Float, nullable=True)
    original_disposition = Column(Text, default="")
    notes = Column(Text, default="")
    created_sim = Column(Float, nullable=False, default=0.0)
    # 同父衣下部件独立身份唯一（标签已全局唯一，这里再加位置不强制，允许同位置多件）
    __table_args__ = (UniqueConstraint("tag", name="uq_garment_parts_tag"),)


class TransferBag(Base):
    """封签周转袋：同目的附件装入并有逐件明细，外部一次交袋。
    临时取件须登记开袋并作废封签；旧封签扫码必须被拒绝。袋号不是父衣号。"""
    __tablename__ = "transfer_bags"
    id = Column(Integer, primary_key=True)
    code = Column(String(64), unique=True, nullable=False)   # 袋号（与父衣号不同体系）
    station = Column(String(64), nullable=False)             # 目的工位
    status = Column(String(16), nullable=False, default=BAG_OPEN)
    seal_serial = Column(String(80), nullable=True)          # 当前有效封签；开袋后置空作废
    seal_generation = Column(Integer, nullable=False, default=0)
    sealed_by = Column(String(64), nullable=True)
    sealed_sim = Column(Float, nullable=True)
    reopen_count = Column(Integer, nullable=False, default=0)
    last_opened_by = Column(String(64), nullable=True)
    last_opened_sim = Column(Float, nullable=True)
    created_by = Column(String(64), nullable=False)
    created_sim = Column(Float, nullable=False, default=0.0)
    note = Column(String(256), default="")


class BagItem(Base):
    """封签袋逐件明细（清单）。保留历史，即使部件已返店/装回。"""
    __tablename__ = "bag_items"
    id = Column(Integer, primary_key=True)
    bag_id = Column(Integer, ForeignKey("transfer_bags.id"), nullable=False)
    part_id = Column(Integer, ForeignKey("garment_parts.id"), nullable=False)
    added_sim = Column(Float, nullable=False, default=0.0)
    removed_sim = Column(Float, nullable=True)
    note = Column(String(256), default="")
    __table_args__ = (UniqueConstraint("bag_id", "part_id", name="uq_bag_item"),)


class PartHandoff(Base):
    """部件/整袋工位交接记录。逐部件：多次扫码；封袋：一次交袋。"""
    __tablename__ = "part_handoffs"
    id = Column(Integer, primary_key=True)
    part_id = Column(Integer, ForeignKey("garment_parts.id"), nullable=True)
    bag_id = Column(Integer, ForeignKey("transfer_bags.id"), nullable=True)
    mode = Column(String(16), nullable=False)   # PER_PART / BAG
    from_station = Column(String(64), default="")
    to_station = Column(String(64), default="")
    scan_count = Column(Integer, nullable=False, default=1)  # 本次交接扫码次数
    sim = Column(Float, nullable=False, default=0.0)
    actor = Column(String(64), nullable=False)
    note = Column(String(256), default="")


class Event(Base):
    """事件日志：责任追踪依据。"""
    __tablename__ = "events"
    id = Column(Integer, primary_key=True)
    sim_now = Column(Float, nullable=False, default=0.0)
    actor = Column(String(64), nullable=False)
    action = Column(String(64), nullable=False)
    detail = Column(Text, default="")
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=True)
    garment_id = Column(Integer, ForeignKey("garments.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
