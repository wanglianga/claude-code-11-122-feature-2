"""演示场景：题目样例 A/B 两批。
A 批（蓝程序）较早接收，B 批（浅色程序）随后；两批各运行 6 分钟，最迟 T+20 完成。
清机表：蓝→浅 5 分钟，浅→蓝 0 分钟；初始设备允许任一程序。
FCFS(AB)：A T+6 好、B T+17 好；调序少清机(BA)：B T+6 好、A T+12 好。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..clock import sim_now
from ..db import get_db
from ..deps import require_roles
from ..events import log_event
from ..models import (
    Batch, BatchItem, Customer, G_APPROVED, G_BATCHED, Garment, Order, Program, User,
)

router = APIRouter(prefix="/api/demo", tags=["demo"])

DEMO_TAGS = ["DEMO-A-001", "DEMO-B-001"]


@router.post("/ab-scenario")
def create_ab_scenario(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("OPERATOR", "INTAKE")),
):
    if db.query(Garment).filter(Garment.tag.in_(DEMO_TAGS)).count():
        raise HTTPException(409, "演示场景已存在（DEMO-A-001 / DEMO-B-001）")
    now = sim_now(db)
    blue = db.query(Program).filter_by(code="BLUE").one()
    light = db.query(Program).filter_by(code="LIGHT").one()

    def mk_order(name, phone):
        customer = db.query(Customer).filter_by(phone=phone).first()
        if not customer:
            customer = Customer(name=name, phone=phone)
            db.add(customer)
            db.flush()
        order = Order(code=f"XD-DEMO-{phone[-2:]}", customer_id=customer.id, created_sim=now)
        db.add(order)
        db.flush()
        return customer, order

    def mk_garment(order, tag, desc, fabric, color, program, customer_name):
        g = Garment(
            tag=tag, order_id=order.id, description=desc, fabric=fabric, color=color,
            damage_notes="（演示）左袖口轻微磨损，收衣时已记录",
            stain_estimate="（演示）预估可淡化，不作保证",
            proposed_program_id=program.id, approved_program_id=program.id,
            approved_by=customer_name, approved_sim=now,
            status=G_BATCHED, created_sim=now,
        )
        db.add(g)
        db.flush()
        return g

    c1, o1 = mk_order("张三（演示）", "13800000001")
    c2, o2 = mk_order("李四（演示）", "13800000002")
    g1 = mk_garment(o1, DEMO_TAGS[0], "蓝色外套", "云绒（虚构）", "深蓝", blue, c1.name)
    g2 = mk_garment(o2, DEMO_TAGS[1], "浅色衬衫", "星麻（虚构）", "米白", light, c2.name)
    for o, c in ((o1, c1), (o2, c2)):
        o.intake_count = 1
        o.count_confirmed_by = c.name
        o.count_confirmed_sim = now
        o.status = "CONFIRMED"

    batch_a = Batch(code="BAT-A", program_id=blue.id, deadline_sim=now + 20,
                    note="演示批A（蓝程序，较早接收）", created_sim=now)
    batch_b = Batch(code="BAT-B", program_id=light.id, deadline_sim=now + 20,
                    note="演示批B（浅色程序）", created_sim=now)
    db.add_all([batch_a, batch_b])
    db.flush()
    db.add_all([BatchItem(batch_id=batch_a.id, garment_id=g1.id),
                BatchItem(batch_id=batch_b.id, garment_id=g2.id)])
    # A 较早接收：ready_seq 更小
    from ..models import B_READY
    batch_a.status = B_READY
    batch_a.ready_at_sim = now
    batch_a.ready_seq = 1
    batch_b.status = B_READY
    batch_b.ready_at_sim = now
    batch_b.ready_seq = 2
    log_event(db, user.name, "DEMO_AB", "载入演示场景：批A（蓝）与批B（浅）就绪，承诺 T+20 前完成")
    db.commit()
    return {
        "batches": [
            {"code": "BAT-A", "program": blue.name, "deadline_sim": batch_a.deadline_sim},
            {"code": "BAT-B", "program": light.name, "deadline_sim": batch_b.deadline_sim},
        ],
        "hint": "到“机台与排程”页分别用 FCFS 与 MIN_CLEANING 预览：AB → A T+6/B T+17；BA → B T+6/A T+12",
    }
