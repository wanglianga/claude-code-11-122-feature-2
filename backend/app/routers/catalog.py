from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import CleaningRule, Machine, Program, User

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/programs")
def list_programs(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [
        {
            "id": p.id, "code": p.code, "name": p.name,
            "minutes": p.minutes, "description": p.description,
        }
        for p in db.query(Program).order_by(Program.id)
    ]


@router.get("/cleaning-rules")
def list_cleaning_rules(db: Session = Depends(get_db), _: User = Depends(current_user)):
    programs = {p.id: p for p in db.query(Program)}
    return [
        {
            "id": r.id,
            "from_program_id": r.from_program_id,
            "to_program_id": r.to_program_id,
            "from_program": programs[r.from_program_id].name,
            "to_program": programs[r.to_program_id].name,
            "minutes": r.minutes,
        }
        for r in db.query(CleaningRule).all()
    ]


@router.get("/machines")
def list_machines(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [
        {"id": m.id, "name": m.name, "state": m.state, "last_program_id": m.last_program_id}
        for m in db.query(Machine).order_by(Machine.id)
    ]
