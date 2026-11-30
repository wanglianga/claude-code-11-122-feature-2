"""排程：一台设备 + 按前后程序确定的清机表。
- FCFS：先到先做；
- MIN_CLEANING：在所有承诺期限内调序，使总清机时间最少（并列时顾客总等待最少）。
只调顺序，绝不替顾客改洗护方案（程序/成员不变）。"""
from itertools import permutations

from sqlalchemy.orm import Session

from .models import Batch, CleaningRule, Machine

CRITERION_FCFS = "FCFS"
CRITERION_MIN_CLEANING = "MIN_CLEANING"
MAX_EXACT = 8  # 超过则退化为贪心


def cleaning_minutes(db: Session, from_program_id: int | None, to_program_id: int) -> int:
    """查清机表。初始设备（from=None）允许任一程序，无需清机；同程序无需清机。"""
    if from_program_id is None or from_program_id == to_program_id:
        return 0
    rule = (
        db.query(CleaningRule)
        .filter_by(from_program_id=from_program_id, to_program_id=to_program_id)
        .first()
    )
    return rule.minutes if rule else 0


def compute_plan(db: Session, machine: Machine, ordered_batches: list[Batch], now: float) -> list[dict]:
    """按给定顺序计算各批：开始、清机、运行、完成、顾客等待、是否逾期。"""
    t = now
    prev_program_id = machine.last_program_id
    entries = []
    for b in ordered_batches:
        cm = cleaning_minutes(db, prev_program_id, b.program_id)
        start = t                      # 批次开始（含清机）
        run_start = t + cm             # 清机结束后开始运行
        finish = run_start + b.program.minutes
        entries.append(
            {
                "batch": b,
                "cleaning_minutes": cm,
                "planned_start": start,
                "planned_run_start": run_start,
                "planned_finish": finish,
                "wait": finish - (b.ready_at_sim or 0.0),  # 顾客等待 = 完成 - 就绪
                "late": finish > b.deadline_sim,
            }
        )
        t = finish
        prev_program_id = b.program_id
    return entries


def _score(entries: list[dict]) -> tuple:
    total_cleaning = sum(e["cleaning_minutes"] for e in entries)
    total_wait = sum(e["wait"] for e in entries)
    late_count = sum(1 for e in entries if e["late"])
    return (late_count, total_cleaning, total_wait)


def schedule(db: Session, machine: Machine, batches: list[Batch], criterion: str, now: float) -> list[dict]:
    """返回排程结果（entries，含顺序）。不落库。"""
    if not batches:
        return []
    if criterion == CRITERION_FCFS:
        ordered = sorted(batches, key=lambda b: (b.ready_at_sim or 0.0, b.ready_seq or 0))
        return compute_plan(db, machine, ordered, now)
    if criterion == CRITERION_MIN_CLEANING:
        best_entries, best_key = None, None
        if len(batches) <= MAX_EXACT:
            candidates = permutations(batches)
        else:  # 贪心：每次选“清机最少、并列等待最少”的下一批
            remaining = list(batches)
            greedy = []
            prev_id, t = machine.last_program_id, now
            while remaining:
                def cost(b):
                    cm = cleaning_minutes(db, prev_id, b.program_id)
                    finish = t + cm + b.program.minutes
                    return (cm, finish)
                nxt = min(remaining, key=cost)
                remaining.remove(nxt)
                greedy.append(nxt)
                prev_id = nxt.program_id
                t = t + cost(nxt)[0] + nxt.program.minutes
            candidates = [tuple(greedy)]
        for cand in candidates:
            entries = compute_plan(db, machine, list(cand), now)
            key = _score(entries)
            if best_key is None or key < best_key:
                best_key, best_entries = key, entries
        return best_entries
    raise ValueError(f"未知调度准则: {criterion}")
