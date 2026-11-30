"""数据模型。所有“时间”字段（*_sim）均为虚拟时钟分钟数（T+分钟），
真实墙钟时间仅用于审计（created_at）。"""
from datetime import datetime, timezone

from sqlalchemy import (
    Column, Integer, String, Text, Float, ForeignKey, DateTime, UniqueConstraint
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
    G_DELIVERED: "已完成交付",
    G_WITHDRAWN: "已撤件（双方确认）",
}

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
