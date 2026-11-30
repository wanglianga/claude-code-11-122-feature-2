"""题目要求的验证场景：
1. 衣物标签重复  2. 程序批准后改动  3. 清机中断  4. 结束回执丢失
5. 少件取衣  6. 两人同时交付同件  7. AB/BA 调度数学  8. 开机核实  9. 订单责任展开
"""
import threading

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import Garment, Machine, Pickup


def auth(client: TestClient, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def program_id(client, h, code):
    programs = client.get("/api/programs", headers=h).json()
    return next(p["id"] for p in programs if p["code"] == code)


def make_order(client, h, tags, program_code="BLUE", phone="13900000001", name="王五"):
    pid = program_id(client, h, program_code)
    r = client.post("/api/orders", json={"customer_name": name, "customer_phone": phone}, headers=h)
    assert r.status_code == 200, r.text
    order = r.json()
    garments = []
    for i, tag in enumerate(tags):
        r = client.post(f"/api/orders/{order['id']}/garments", headers=h, json={
            "tag": tag, "description": f"衣物{i+1}", "fabric": "云绒（虚构）", "color": "蓝",
            "damage_notes": "无", "stain_estimate": "预估可淡化，不作保证",
            "proposed_program_id": pid,
        })
        assert r.status_code == 200, r.text
        garments.append(r.json())
    r = client.post(f"/api/orders/{order['id']}/confirm-count",
                    json={"customer_name": name}, headers=h)
    assert r.status_code == 200, r.text
    order = r.json()  # 确认后的订单（含 intake_count）
    for g in garments:
        r = client.post(f"/api/garments/{g['id']}/approve",
                        json={"customer_name": name}, headers=h)
        assert r.status_code == 200, r.text
    return order, garments


def batch_and_run(client, h, garment_ids, program_code="BLUE", deadline=100.0,
                  lose_receipt=False, tick_to_finish=True):
    """建批→就绪→排程→开机→(清机)→接收→运行→结束。返回 run dict。"""
    pid = program_id(client, h, program_code)
    r = client.post("/api/batches", json={"program_id": pid, "deadline_sim": deadline}, headers=h)
    assert r.status_code == 200, r.text
    batch = r.json()
    r = client.post(f"/api/batches/{batch['id']}/items",
                    json={"garment_ids": garment_ids}, headers=h)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/batches/{batch['id']}/ready", headers=h)
    assert r.status_code == 200, r.text
    r = client.post("/api/machines/1/schedule/commit", json={"criterion": "FCFS"}, headers=h)
    assert r.status_code == 200, r.text
    run = r.json()[0]
    r = client.post("/api/machines/1/runs/start-next", headers=h)
    assert r.status_code == 200, r.text
    run = r.json()
    if run["status"] == "CLEANING_PENDING":
        client.post(f"/api/runs/{run['id']}/device/start-cleaning", headers=h)
        client.post("/api/sim/tick", json={"minutes": run["planned_cleaning_minutes"]}, headers=h)
        r = client.post(f"/api/runs/{run['id']}/device/confirm-cleaning", headers=h)
        assert r.status_code == 200, r.text
    r = client.post(f"/api/runs/{run['id']}/device/accept", headers=h)
    assert r.status_code == 200, r.text
    if tick_to_finish:
        client.post("/api/sim/tick", json={"minutes": run["program_minutes"]}, headers=h)
        r = client.post(f"/api/runs/{run['id']}/device/finish",
                        json={"lose_receipt": lose_receipt}, headers=h)
        assert r.status_code == 200, r.text
        run = r.json()
    return run


def qc_deliverable(client, h, garment_id):
    r = client.post(f"/api/garments/{garment_id}/qc",
                    json={"result": "DELIVERABLE", "note": "合格"}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- 1. 标签重复 ----------

def test_duplicate_tag_rejected(client):
    h = auth(client)
    r = client.post("/api/orders", json={"customer_name": "甲", "customer_phone": "13700000001"}, headers=h)
    order = r.json()
    body = {"tag": "TAG-001", "description": "外套"}
    assert client.post(f"/api/orders/{order['id']}/garments", json=body, headers=h).status_code == 200
    r = client.post(f"/api/orders/{order['id']}/garments", json=body, headers=h)
    assert r.status_code == 409 and "唯一" in r.json()["detail"]


# ---------- 2. 数量确认后固定；新增/撤件须双方确认 ----------

def test_count_fixed_and_changes_need_both_sides(client):
    h = auth(client)
    order, garments = make_order(client, h, ["T-1", "T-2"])
    assert order["intake_count"] == 2
    # 直接新增被拒
    r = client.post(f"/api/orders/{order['id']}/garments",
                    json={"tag": "T-3", "description": "衬衫"}, headers=h)
    assert r.status_code == 409 and "变更" in r.json()["detail"]
    # 新增件变更：申请→顾客确认→生效
    r = client.post(f"/api/orders/{order['id']}/changes", headers=h,
                    json={"type": "ADD", "garments": [{"tag": "T-3", "description": "衬衫"}]})
    assert r.status_code == 200, r.text
    change_id = r.json()["id"]
    r = client.post(f"/api/changes/{change_id}/confirm",
                    json={"customer_name": "王五"}, headers=h)
    assert r.status_code == 200 and r.json()["intake_count"] == 3
    # 撤件变更：申请→顾客确认→衣物 WITHDRAWN
    r = client.post(f"/api/orders/{order['id']}/changes", headers=h,
                    json={"type": "REMOVE", "garment_ids": [garments[0]["id"]]})
    change_id = r.json()["id"]
    r = client.post(f"/api/changes/{change_id}/confirm",
                    json={"customer_name": "王五"}, headers=h)
    assert r.json()["intake_count"] == 2
    detail = client.get(f"/api/orders/{order['id']}", headers=h).json()
    withdrawn = [g for g in detail["garments"] if g["status"] == "WITHDRAWN"]
    assert len(withdrawn) == 1


# ---------- 3. 程序批准后改动 ----------

def test_program_locked_after_approval(client):
    h = auth(client)
    order, garments = make_order(client, h, ["T-10"])
    g = garments[0]
    soft = program_id(client, h, "SOFT")
    # 直接改已批准程序 → 409
    r = client.patch(f"/api/garments/{g['id']}/program",
                     json={"program_id": soft}, headers=h)
    assert r.status_code == 409 and "变更" in r.json()["detail"]
    # 程序变更申请 → 顾客确认 → 生效
    r = client.post(f"/api/garments/{g['id']}/program-changes",
                    json={"new_program_id": soft, "reason": "顾客改主意"}, headers=h)
    assert r.status_code == 200, r.text
    pc_id = r.json()["id"]
    r = client.post(f"/api/program-changes/{pc_id}/confirm",
                    json={"customer_name": "王五"}, headers=h)
    assert r.status_code == 200
    g2 = client.get(f"/api/garments/{g['id']}", headers=h).json()
    assert g2["approved_program"]["name"] == "柔护程序"


# ---------- 4. 清机中断 ----------

def test_cleaning_interruption_must_restart(client):
    h = auth(client)
    # 先跑一个蓝程序批，使设备 last_program=蓝
    _, g1 = make_order(client, h, ["C-1"], "BLUE", phone="13700000011")
    batch_and_run(client, h, [g1[0]["id"]], "BLUE")
    # 浅程序批：蓝→浅需清机 5 分钟
    _, g2 = make_order(client, h, ["C-2"], "LIGHT", phone="13700000012")
    pid = program_id(client, h, "LIGHT")
    r = client.post("/api/batches", json={"program_id": pid, "deadline_sim": 200}, headers=h)
    batch = r.json()
    client.post(f"/api/batches/{batch['id']}/items", json={"garment_ids": [g2[0]["id"]]}, headers=h)
    client.post(f"/api/batches/{batch['id']}/ready", headers=h)
    run = client.post("/api/machines/1/schedule/commit", json={"criterion": "FCFS"}, headers=h).json()[0]
    assert run["planned_cleaning_minutes"] == 5
    run = client.post("/api/machines/1/runs/start-next", headers=h).json()
    assert run["status"] == "CLEANING_PENDING"
    client.post(f"/api/runs/{run['id']}/device/start-cleaning", headers=h)
    client.post("/api/sim/tick", json={"minutes": 3}, headers=h)
    # 清机不足 5 分钟，设备拒绝确认
    r = client.post(f"/api/runs/{run['id']}/device/confirm-cleaning", headers=h)
    assert r.status_code == 409
    # 清机中断：已计时作废，须重新清机
    r = client.post(f"/api/runs/{run['id']}/device/interrupt-cleaning", headers=h)
    assert r.json()["status"] == "CLEANING_PENDING"
    r = client.post(f"/api/runs/{run['id']}/device/confirm-cleaning", headers=h)
    assert r.status_code == 409  # 未重新开始清机
    client.post(f"/api/runs/{run['id']}/device/start-cleaning", headers=h)
    client.post("/api/sim/tick", json={"minutes": 5}, headers=h)
    r = client.post(f"/api/runs/{run['id']}/device/confirm-cleaning", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "AWAIT_ACCEPT"


# ---------- 5. 结束回执丢失 ----------

def test_lost_receipt_blocks_qc_and_next_batch(client):
    h = auth(client)
    _, g1 = make_order(client, h, ["R-1"], "BLUE", phone="13700000021")
    run = batch_and_run(client, h, [g1[0]["id"]], "BLUE", lose_receipt=True)
    assert run["status"] == "AWAIT_RECEIPT"
    # 衣物仍记机内，不能质检（回执≠质检，回执缺失更不能）
    g = client.get(f"/api/garments/{g1[0]['id']}", headers=h).json()
    assert g["status"] == "IN_MACHINE"
    r = client.post(f"/api/garments/{g1[0]['id']}/qc",
                    json={"result": "DELIVERABLE"}, headers=h)
    assert r.status_code == 409
    # 未完成不能跳到下一批
    _, g2 = make_order(client, h, ["R-2"], "LIGHT", phone="13700000022")
    pid = program_id(client, h, "LIGHT")
    b = client.post("/api/batches", json={"program_id": pid, "deadline_sim": 300}, headers=h).json()
    client.post(f"/api/batches/{b['id']}/items", json={"garment_ids": [g2[0]["id"]]}, headers=h)
    client.post(f"/api/batches/{b['id']}/ready", headers=h)
    client.post("/api/machines/1/schedule/commit", json={"criterion": "FCFS"}, headers=h)
    r = client.post("/api/machines/1/runs/start-next", headers=h)
    assert r.status_code == 409 and "不能跳到下一批" in r.json()["detail"]
    # 请求重发回执 → 完成 → 可质检
    r = client.post(f"/api/runs/{run['id']}/device/resend-receipt", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "DONE"
    g = client.get(f"/api/garments/{g1[0]['id']}", headers=h).json()
    assert g["status"] == "WASHED"  # 出机待质检：回执登记≠已质检
    qc_deliverable(client, h, g1[0]["id"])


# ---------- 6. 少件取衣 ----------

def test_partial_pickup_keeps_responsibility(client):
    h = auth(client)
    order, garments = make_order(client, h, ["P-1", "P-2", "P-3"], "BLUE")
    batch_and_run(client, h, [g["id"] for g in garments], "BLUE")
    for g in garments:
        qc_deliverable(client, h, g["id"])
    r = client.post("/api/pickups", json={"order_id": order["id"]}, headers=h)
    pickup = r.json()
    # 只扫描交付 1 件（明确领部分）
    r = client.post(f"/api/pickups/{pickup['id']}/scan", json={"tag": "P-1"}, headers=h)
    assert r.status_code == 200
    client.post(f"/api/pickups/{pickup['id']}/close", headers=h)
    detail = client.get(f"/api/orders/{order['id']}", headers=h).json()
    assert detail["status"] != "COMPLETED"  # 不能用完成掩盖少件
    assert detail["delivered_count"] == 1
    assert detail["outstanding_count"] == 2
    tags = {o["tag"] for o in detail["outstanding"]}
    assert tags == {"P-2", "P-3"}
    assert all("门店" in o["responsibility"] or "待" in o["responsibility"]
               for o in detail["outstanding"])


# ---------- 7. 两人同时交付同件 ----------

def test_double_delivery_rejected_sequential(client):
    h = auth(client)
    order, garments = make_order(client, h, ["D-1"], "BLUE")
    batch_and_run(client, h, [garments[0]["id"]], "BLUE")
    qc_deliverable(client, h, garments[0]["id"])
    p1 = client.post("/api/pickups", json={"order_id": order["id"]}, headers=h).json()
    p2 = client.post("/api/pickups", json={"order_id": order["id"]}, headers=h).json()
    assert client.post(f"/api/pickups/{p1['id']}/scan", json={"tag": "D-1"}, headers=h).status_code == 200
    r = client.post(f"/api/pickups/{p2['id']}/scan", json={"tag": "D-1"}, headers=h)
    assert r.status_code == 409


def test_double_delivery_rejected_concurrent(client):
    """真实并发：两个会话同时交付同一件，数据库层面只允许一个成功。"""
    h = auth(client)
    order, garments = make_order(client, h, ["D-9"], "BLUE")
    batch_and_run(client, h, [garments[0]["id"]], "BLUE")
    qc_deliverable(client, h, garments[0]["id"])
    gid = garments[0]["id"]

    from app.routers.pickups import _deliver_one
    results = []

    def worker():
        db = SessionLocal()
        try:
            p = Pickup(order_id=order["id"], clerk="并发测试", created_sim=0)
            db.add(p)
            db.commit()
            g = db.get(Garment, gid)
            _deliver_one(db, p, g, "并发测试")
            db.commit()
            results.append("ok")
        except Exception as e:
            db.rollback()
            results.append(type(e).__name__)
        finally:
            db.close()

    t1, t2 = threading.Thread(target=worker), threading.Thread(target=worker)
    t1.start(); t2.start(); t1.join(); t2.join()
    assert results.count("ok") == 1, f"并发交付应只有一人成功: {results}"
    db = SessionLocal()
    try:
        assert db.get(Garment, gid).status == "DELIVERED"
    finally:
        db.close()


# ---------- 8. AB/BA 调度数学（题目样例） ----------

def test_ab_ba_schedule_math(client):
    h = auth(client)
    r = client.post("/api/demo/ab-scenario", headers=h)
    assert r.status_code == 200, r.text
    # FCFS（先到先做）：AB → A 第6分钟好、B 第17分钟好（含蓝→浅清机5分钟）
    fcfs = client.get("/api/machines/1/schedule/preview?criterion=FCFS", headers=h).json()
    assert fcfs["feasible"]
    by_code = {e["batch_code"]: e for e in fcfs["entries"]}
    assert by_code["BAT-A"]["planned_finish"] == 6
    assert by_code["BAT-B"]["planned_finish"] == 17
    assert by_code["BAT-B"]["cleaning_minutes"] == 5
    assert fcfs["total_cleaning"] == 5
    # MIN_CLEANING（期限内调序少清机）：BA → B 第6分钟好、A 第12分钟好（浅→蓝免清机）
    opt = client.get("/api/machines/1/schedule/preview?criterion=MIN_CLEANING", headers=h).json()
    assert opt["feasible"]
    by_code = {e["batch_code"]: e for e in opt["entries"]}
    assert by_code["BAT-B"]["planned_finish"] == 6
    assert by_code["BAT-A"]["planned_finish"] == 12
    assert opt["total_cleaning"] == 0
    # 两路都合规（≤T+20），但早客 A 等待不同：6 vs 12
    assert by_code["BAT-A"]["wait"] == 12
    fcfs_wait_a = {e["batch_code"]: e for e in fcfs["entries"]}["BAT-A"]["wait"]
    assert fcfs_wait_a == 6
    # 实际按 MIN_CLEANING 执行：先 B 后 A，清机也需设备确认流程
    runs = client.post("/api/machines/1/schedule/commit",
                       json={"criterion": "MIN_CLEANING"}, headers=h).json()
    assert [r["batch_code"] for r in runs] == ["BAT-B", "BAT-A"]
    r = client.post("/api/machines/1/runs/start-next", headers=h).json()
    assert r["status"] == "AWAIT_ACCEPT"  # 初始设备允许任一程序，首批免清机
    client.post(f"/api/runs/{r['id']}/device/accept", headers=h)
    client.post("/api/sim/tick", json={"minutes": 6}, headers=h)
    r = client.post(f"/api/runs/{r['id']}/device/finish", json={"lose_receipt": False}, headers=h).json()
    assert r["finish_sim"] == 6  # B 第 6 分钟好
    r = client.post("/api/machines/1/runs/start-next", headers=h).json()
    assert r["status"] == "AWAIT_ACCEPT"  # 浅→蓝免清机
    client.post(f"/api/runs/{r['id']}/device/accept", headers=h)
    client.post("/api/sim/tick", json={"minutes": 6}, headers=h)
    r = client.post(f"/api/runs/{r['id']}/device/finish", json={"lose_receipt": False}, headers=h).json()
    assert r["finish_sim"] == 12  # A 第 12 分钟好


# ---------- 9. 开机核实 ----------

def test_batch_and_start_verification(client):
    h = auth(client)
    # 未批准程序的衣物不能入批
    r = client.post("/api/orders", json={"customer_name": "乙", "customer_phone": "13700000031"}, headers=h)
    order = r.json()
    pid = program_id(client, h, "BLUE")
    g = client.post(f"/api/orders/{order['id']}/garments", headers=h,
                    json={"tag": "V-1", "proposed_program_id": pid}).json()
    b = client.post("/api/batches", json={"program_id": pid, "deadline_sim": 50}, headers=h).json()
    r = client.post(f"/api/batches/{b['id']}/items", json={"garment_ids": [g["id"]]}, headers=h)
    assert r.status_code == 409 and "批准" in r.json()["detail"]
    # 批准后入批；不能再被别批占用
    client.post(f"/api/garments/{g['id']}/approve", json={"customer_name": "乙"}, headers=h)
    assert client.post(f"/api/batches/{b['id']}/items",
                       json={"garment_ids": [g["id"]]}, headers=h).status_code == 200
    b2 = client.post("/api/batches", json={"program_id": pid, "deadline_sim": 50}, headers=h).json()
    r = client.post(f"/api/batches/{b2['id']}/items", json={"garment_ids": [g["id"]]}, headers=h)
    assert r.status_code == 409 and "占用" in r.json()["detail"]
    # 就绪后成员固定
    client.post(f"/api/batches/{b['id']}/ready", headers=h)
    r = client.post(f"/api/batches/{b['id']}/items", json={"garment_ids": []}, headers=h)
    assert r.status_code == 409


# ---------- 10. 订单展开：位置/质量/批准依据/责任 ----------

def test_order_detail_shows_responsibility(client):
    h = auth(client)
    order, garments = make_order(client, h, ["X-1", "X-2"], "BLUE")
    batch_and_run(client, h, [garments[0]["id"], garments[1]["id"]], "BLUE")
    qc_deliverable(client, h, garments[0]["id"])
    # 第二件质检待顾客决定
    r = client.post(f"/api/garments/{garments[1]['id']}/qc",
                    json={"result": "PENDING_CUSTOMER", "note": "污渍淡化程度需顾客确认"}, headers=h)
    assert r.status_code == 200
    detail = client.get(f"/api/orders/{order['id']}", headers=h).json()
    by_tag = {g["tag"]: g for g in detail["garments"]}
    g1, g2 = by_tag["X-1"], by_tag["X-2"]
    assert g1["location"] == "可取区"
    assert g1["approved_program"]["name"] == "蓝程序"
    assert g1["approved_by"] == "王五"  # 批准依据
    assert g1["latest_qc"]["result"] == "DELIVERABLE"
    assert g2["status"] == "PENDING_CUSTOMER"
    assert "待顾客决定" in g2["responsibility"]
    assert detail["outstanding_count"] == 2  # 均未交付，责任都在门店
    actions = [e["action"] for e in detail["events"]]
    for expected in ("COUNT_CONFIRM", "PROGRAM_APPROVE", "GARMENT_IN_MACHINE",
                     "GARMENT_WASHED", "QC_RECORD"):
        assert expected in actions
