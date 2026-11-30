from sqlalchemy.orm import Session

from .clock import sim_now
from .models import Event


def log_event(
    db: Session,
    actor: str,
    action: str,
    detail: str = "",
    order_id: int | None = None,
    garment_id: int | None = None,
) -> None:
    db.add(
        Event(
            sim_now=sim_now(db),
            actor=actor,
            action=action,
            detail=detail,
            order_id=order_id,
            garment_id=garment_id,
        )
    )
