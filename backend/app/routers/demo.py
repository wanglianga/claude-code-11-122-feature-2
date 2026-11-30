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
    Batch, BatchItem, Customer, G_APPROVED, G_BATCHED, Garment, GarmentPart, Order,
    P_DECLARED, Program, User,
)

router = APIRouter(prefix="/api/demo", tags=["demo"])

DEMO_TAGS = ["DEMO-A-001", "DEMO-B-001"]
PART_DEMO_TAG = "DEMO-PART-001"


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


@router.post("/part-scenario")
def create_part_scenario(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("INTAKE", "OPERATOR")),
):
    """可拆部件演示：一件带两条腰带(同型号)+领饰的父衣。
    已与顾客确认三件可拆部件；演示“同型号不互换、各走不同工艺、待齐套”的操作。
    返回父衣与部件清单。"""
    if db.query(Garment).filter_by(tag=PART_DEMO_TAG).count():
        raise HTTPException(409, f"可拆部件演示已存在（父衣 {PART_DEMO_TAG}）")
    now = sim_now(db)
    blue = db.query(Program).filter_by(code="BLUE").one()
    phone = "13800000009"
    customer = db.query(Customer).filter_by(phone=phone).first()
    if not customer:
        customer = Customer(name="孙七（演示）", phone=phone)
        db.add(customer)
        db.flush()
    order = Order(code="XD-DEMO-PART", customer_id=customer.id, created_sim=now,
                  intake_count=1, count_confirmed_by=customer.name,
                  count_confirmed_sim=now, status="CONFIRMED")
    db.add(order)
    db.flush()
    g = Garment(
        tag=PART_DEMO_TAG, order_id=order.id, description="礼服外套（含可拆腰带×2、领饰×1）",
        fabric="幻丝（虚构）", color="深蓝",
        damage_notes="（演示）收衣时记录面料轻微勾丝", stain_estimate="（演示）预估可淡化，不作保证",
        proposed_program_id=blue.id, approved_program_id=blue.id,
        approved_by=customer.name, approved_sim=now,
        status=G_APPROVED, created_sim=now,
    )
    db.add(g)
    db.flush()
    parts_spec = [
        ("腰带", "左腰", "BELT-S", "左侧主腰带，独立皮革护理"),
        ("腰带", "右腰", "BELT-S", "右侧主腰带，同型号但不得与左腰互换"),
        ("领饰", "领口", "COLLAR-M", "领口装饰，单独轻柔工艺"),
    ]
    parts = []
    for i, (kind, pos, model, note) in enumerate(parts_spec, start=1):
        p = GarmentPart(
            parent_garment_id=g.id, tag=f"{PART_DEMO_TAG}-P{i:02d}", kind=kind,
            position=pos, model_code=model, confirmed_by=customer.name,
            confirmed_sim=now, status=P_DECLARED, created_sim=now, notes=note,
        )
        db.add(p)
        parts.append(p)
    db.flush()
    log_event(db, user.name, "DEMO_PART",
              f"载入可拆部件演示：父衣 {g.tag} 与顾客确认 3 件可拆部件"
              f"（左腰/右腰同型号 {parts_spec[0][2]}、领饰）",
              order_id=order.id, garment_id=g.id)
    db.commit()
    return {
        "parent_garment": {"id": g.id, "tag": g.tag, "status": g.status},
        "parts": [
            {"id": p.id, "tag": p.tag, "kind": p.kind, "position": p.position,
             "model_code": p.model_code}
            for p in parts
        ],
        "hint": "到「可拆部件」页：逐件拆卸→分派工位（逐件或封签袋）→工位完成→返店→"
                "按父衣/位置装回；同型号左右腰带不可互换；父衣先洗完但部件在外时显示待齐套。",
    }
