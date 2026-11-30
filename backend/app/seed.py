"""初始数据：账号、虚构程序、清机表、设备、虚拟时钟。
所有织物/程序/设备均为虚构规则，不构成真实化学处理建议。"""
from sqlalchemy.orm import Session

from .models import CleaningRule, Machine, Program, SimClock, User
from .security import hash_password

USERS = [
    ("admin", "admin123", "店长·管理员", "ADMIN"),
    ("intake", "intake123", "收衣员·小收", "INTAKE"),
    ("operator", "operator123", "机台员·小机", "OPERATOR"),
    ("qc", "qc123", "质检员·小检", "QC"),
    ("clerk", "clerk123", "取衣员·小取", "CLERK"),
]

# (code, name, minutes, description) —— 虚构程序
PROGRAMS = [
    ("BLUE", "蓝程序", 6, "虚构程序：适用于深蓝色系织物的标准洗护（演示规则，非真实建议）"),
    ("LIGHT", "浅色程序", 6, "虚构程序：适用于浅色系织物的标准洗护（演示规则，非真实建议）"),
    ("SOFT", "柔护程序", 8, "虚构程序：轻柔洗护（演示规则，非真实建议）"),
    ("STRONG", "强净程序", 10, "虚构程序：加强洗护（演示规则，非真实建议）"),
]

# (from_code, to_code, minutes) —— 清机表：按前后程序确定
CLEANING_RULES = [
    ("BLUE", "LIGHT", 5),   # 蓝后浅需清机 5 分钟
    ("LIGHT", "BLUE", 0),   # 浅后蓝不需清机
    ("BLUE", "SOFT", 3),
    ("SOFT", "BLUE", 2),
    ("BLUE", "STRONG", 4),
    ("STRONG", "BLUE", 4),
    ("LIGHT", "SOFT", 2),
    ("SOFT", "LIGHT", 3),
    ("LIGHT", "STRONG", 4),
    ("STRONG", "LIGHT", 5),
    ("SOFT", "STRONG", 3),
    ("STRONG", "SOFT", 4),
]


def seed(db: Session) -> None:
    if db.query(User).count() == 0:
        for username, password, name, role in USERS:
            db.add(User(username=username, password_hash=hash_password(password),
                        name=name, role=role))
    if db.query(Program).count() == 0:
        for code, name, minutes, desc in PROGRAMS:
            db.add(Program(code=code, name=name, minutes=minutes, description=desc))
        db.flush()
        programs = {p.code: p for p in db.query(Program)}
        for f, t, m in CLEANING_RULES:
            db.add(CleaningRule(from_program_id=programs[f].id,
                                to_program_id=programs[t].id, minutes=m))
    if db.query(Machine).count() == 0:
        db.add(Machine(name="XY-01 星云洗护机（虚构设备）", state="IDLE", last_program_id=None))
    if db.get(SimClock, 1) is None:
        db.add(SimClock(id=1, now=0.0))
    db.commit()
