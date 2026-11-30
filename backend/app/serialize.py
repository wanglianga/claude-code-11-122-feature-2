"""序列化辅助：把模型转成前端可直接展示的 dict。"""
from sqlalchemy.orm import Session

from .models import (
    Batch, BatchItem, Event, GARMENT_LOCATION, GARMENT_RESPONSIBILITY,
    Garment, GarmentPart, MachineRun, Order, PART_LOCATION, PickupItem, Program, QCRecord,
    part_next_responsible,
)
from .parts_service import RESOLVED_PART_STATES, next_responsible, parts_of


def part_dict(p: GarmentPart) -> dict:
    return {
        "id": p.id,
        "tag": p.tag,
        "parent_garment_id": p.parent_garment_id,
        "kind": p.kind,
        "position": p.position,
        "model_code": p.model_code,
        "status": p.status,
        "status_label": PART_LOCATION.get(p.status, p.status),
        "next_responsible": part_next_responsible(p.status),
        "station": p.station,
        "bag_id": p.bag_id,
        "handoff_mode": p.handoff_mode,
        "replaced": p.replaced,
        "authorized_by": p.authorized_by,
        "authorized_sim": p.authorized_sim,
        "original_disposition": p.original_disposition,
        "confirmed_by": p.confirmed_by,
        "confirmed_sim": p.confirmed_sim,
        "detached_sim": p.detached_sim,
        "out_sim": p.out_sim,
        "processed_sim": p.processed_sim,
        "returned_sim": p.returned_sim,
        "assembled_sim": p.assembled_sim,
        "notes": p.notes,
        "resolved": p.status in RESOLVED_PART_STATES,
    }


def garment_dict(db: Session, g: Garment) -> dict:
    batch = (
        db.query(Batch)
        .join(BatchItem, BatchItem.batch_id == Batch.id)
        .filter(BatchItem.garment_id == g.id, Batch.status.notin_(["DONE", "CANCELLED"]))
        .first()
    )
    latest_qc = (
        db.query(QCRecord)
        .filter_by(garment_id=g.id)
        .order_by(QCRecord.id.desc())
        .first()
    )
    program = db.get(Program, g.approved_program_id) if g.approved_program_id else None
    proposed = db.get(Program, g.proposed_program_id) if g.proposed_program_id else None
    parts = parts_of(db, g.id)
    open_parts = [p for p in parts if p.status not in RESOLVED_PART_STATES]
    return {
        "id": g.id,
        "tag": g.tag,
        "order_id": g.order_id,
        "description": g.description,
        "fabric": g.fabric,
        "color": g.color,
        "photo_url": f"/uploads/{g.photo_path}" if g.photo_path else None,
        "damage_notes": g.damage_notes,
        "stain_estimate": g.stain_estimate,
        "status": g.status,
        "location": GARMENT_LOCATION.get(g.status, g.status),
        "responsibility": GARMENT_RESPONSIBILITY.get(g.status, ""),
        "rework_count": g.rework_count,
        "proposed_program": proposed and {"id": proposed.id, "name": proposed.name},
        "approved_program": program and {"id": program.id, "name": program.name},
        "approved_by": g.approved_by,
        "approved_sim": g.approved_sim,
        "current_batch": batch and {"id": batch.id, "code": batch.code, "status": batch.status},
        "latest_qc": latest_qc and {
            "result": latest_qc.result, "note": latest_qc.note,
            "inspector": latest_qc.inspector, "created_sim": latest_qc.created_sim,
        },
        "delivered_pickup_id": g.delivered_pickup_id,
        # ---------- 可拆部件 / 齐套 ----------
        "parts": [part_dict(p) for p in parts],
        "part_count": len(parts),
        "open_part_count": len(open_parts),
        "has_open_parts": bool(open_parts),
        "complete_set": bool(parts) and not open_parts,
    }


def order_summary(db: Session, o: Order) -> dict:
    garments = db.query(Garment).filter_by(order_id=o.id).all()
    outstanding = [g for g in garments if g.status not in ("DELIVERED", "WITHDRAWN")]
    awaiting_set = [g for g in garments if g.status == "AWAITING_SET"]
    return {
        "id": o.id,
        "code": o.code,
        "customer": {"id": o.customer.id, "name": o.customer.name, "phone": o.customer.phone},
        "status": o.status,
        "intake_count": o.intake_count,
        "count_confirmed_by": o.count_confirmed_by,
        "count_confirmed_sim": o.count_confirmed_sim,
        "garment_count": len([g for g in garments if g.status != "WITHDRAWN"]),
        "delivered_count": len([g for g in garments if g.status == "DELIVERED"]),
        "outstanding_count": len(outstanding),
        "awaiting_set_count": len(awaiting_set),
        "created_sim": o.created_sim,
    }


def order_detail(db: Session, o: Order) -> dict:
    data = order_summary(db, o)
    garments = (
        db.query(Garment).filter_by(order_id=o.id).order_by(Garment.id).all()
    )
    data["garments"] = [garment_dict(db, g) for g in garments]
    data["outstanding"] = [
        {
            "garment_id": g.id,
            "tag": g.tag,
            "status": g.status,
            "location": GARMENT_LOCATION.get(g.status, g.status),
            "responsibility": GARMENT_RESPONSIBILITY.get(g.status, ""),
        }
        for g in garments
        if g.status not in ("DELIVERED", "WITHDRAWN")
    ]
    # 缺件父衣：待齐套的衣物 + 下一位责任人，取衣/追踪页直接展示
    data["awaiting_set"] = [
        {
            "garment_id": gc["id"], "tag": gc["tag"], "status": gc["status"],
            "open_parts": [
                {
                    "tag": p["tag"], "kind": p["kind"], "position": p["position"],
                    "status": p["status"], "status_label": p["status_label"],
                    "next_responsible": p["next_responsible"],
                }
                for p in gc["parts"] if not p["resolved"]
            ],
            "next_responsible": next_responsible(db, db.get(Garment, gc["id"])),
        }
        for gc in data["garments"]
        if gc["status"] == "AWAITING_SET"
    ]
    events = (
        db.query(Event)
        .filter(
            (Event.order_id == o.id)
            | Event.garment_id.in_([g.id for g in garments] or [0])
        )
        .order_by(Event.id)
        .all()
    )
    data["events"] = [
        {
            "id": e.id, "sim_now": e.sim_now, "actor": e.actor,
            "action": e.action, "detail": e.detail, "garment_id": e.garment_id,
        }
        for e in events
    ]
    return data


def run_dict(db: Session, r: MachineRun) -> dict:
    b = r.batch
    items = db.query(BatchItem).filter_by(batch_id=b.id).count()
    return {
        "id": r.id,
        "machine_id": r.machine_id,
        "batch_id": b.id,
        "batch_code": b.code,
        "program": b.program.name,
        "program_minutes": b.program.minutes,
        "item_count": items,
        "seq": r.seq,
        "status": r.status,
        "planned_cleaning_minutes": r.planned_cleaning_minutes,
        "planned_start": r.planned_start,
        "planned_finish": r.planned_finish,
        "cleaning_started_sim": r.cleaning_started_sim,
        "cleaning_done_sim": r.cleaning_done_sim,
        "cleaning_interruptions": r.cleaning_interruptions,
        "accept_sim": r.accept_sim,
        "run_ended_sim": r.run_ended_sim,
        "receipt_sim": r.receipt_sim,
        "finish_sim": r.finish_sim,
        "wait": (r.finish_sim - (b.ready_at_sim or 0.0)) if r.finish_sim is not None else None,
        "deadline_sim": b.deadline_sim,
    }
