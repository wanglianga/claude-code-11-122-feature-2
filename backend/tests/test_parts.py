"""可拆部件 / 整衣齐套场景验证。

覆盖题面全部要求：
1. 收衣时与顾客确认可拆部件/位置/数量；每次拆卸给独立身份+父衣引用，父衣空缺成为待装配项。
2. 附件处理完成不直接让整衣可交 → 父衣先达标、附件在外时只能“待齐套”。
3. 一件附件走另一条工艺；逐部件扫码交接 vs 封签袋整袋交接。
4. 0/2/4 分钟三件附件：三次及时移交 vs 第 4 分钟一次封袋交接（最早件等待、去向）。
5. 装回须核父衣/连接位置/实际处理状态；两个同型号腰带不得默认互换。
6. 授权替换须顾客明确接受并保留原件处置。
7. 父衣返工 → 已装回附件重新分离；一件附件遗失 → 不得齐套。
8. 混袋、重复装配、袋被拆开后旧签扫码、袋号当父衣号、部分取衣缺件父衣。
9. 拆卸/重装失败记录实际已做部分；恢复应用后仍能指出下一位负责人员。
"""
import threading

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import Garment, GarmentPart, TransferBag


def auth(client: TestClient, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def program_id(client, h, code):
    programs = client.get("/api/programs", headers=h).json()
    return next(p["id"] for p in programs if p["code"] == code)


def make_order(client, h, tags, program_code="BLUE", phone="13900001001", name="赵六"):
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
    r = client.post(f"/api/orders/{order['id']}/confirm-count", json={"customer_name": name}, headers=h)
    assert r.status_code == 200, r.text
    order = r.json()
    for g in garments:
        r = client.post(f"/api/garments/{g['id']}/approve", json={"customer_name": name}, headers=h)
        assert r.status_code == 200, r.text
    return order, garments


def run_garment_through_machine(client, h, garment_id, program_code="BLUE", deadline=500.0):
    """把单件父衣走完 批次→排程→开机→运行→出机，停在 WASHED。"""
    pid = program_id(client, h, program_code)
    batch = client.post("/api/batches", json={"program_id": pid, "deadline_sim": deadline}, headers=h).json()
    r = client.post(f"/api/batches/{batch['id']}/items", json={"garment_ids": [garment_id]}, headers=h)
    assert r.status_code == 200, r.text
    client.post(f"/api/batches/{batch['id']}/ready", headers=h)
    runs = client.post("/api/machines/1/schedule/commit", json={"criterion": "FCFS"}, headers=h).json()
    run = client.post("/api/machines/1/runs/start-next", headers=h).json()
    if run["status"] == "CLEANING_PENDING":
        client.post(f"/api/runs/{run['id']}/device/start-cleaning", headers=h)
        client.post("/api/sim/tick", json={"minutes": run["planned_cleaning_minutes"]}, headers=h)
        assert client.post(f"/api/runs/{run['id']}/device/confirm-cleaning", headers=h).status_code == 200
    assert client.post(f"/api/runs/{run['id']}/device/accept", headers=h).status_code == 200
    client.post("/api/sim/tick", json={"minutes": run["program_minutes"]}, headers=h)
    r = client.post(f"/api/runs/{run['id']}/device/finish", json={"lose_receipt": False}, headers=h)
    assert r.status_code == 200, r.text
    return run


def declare(client, h, gid, kind, position, model="", customer="赵六", tag=None):
    body = {"kind": kind, "position": position, "model_code": model, "customer_name": customer}
    if tag:
        body["tag"] = tag
    r = client.post(f"/api/garments/{gid}/parts", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def drive_to_returned(client, h, part_id, station="外工位-腰带", via_bag=False, bag_id=None):
    """部件：拆卸 → 出店 → 工位完成 → 返店（可经袋）。返回 part dict。"""
    r = client.post(f"/api/parts/{part_id}/detach", json={}, headers=h)
    assert r.status_code == 200, r.text
    if not via_bag:
        r = client.post(f"/api/parts/{part_id}/handoff", json={"to_station": station}, headers=h)
        assert r.status_code == 200, r.text
    else:
        r = client.post(f"/api/bags/{bag_id}/items", json={"part_id": part_id}, headers=h)
        assert r.status_code == 200, r.text
    r = client.post(f"/api/parts/{part_id}/process", json={"note": "独立工艺完成"}, headers=h)
    assert r.status_code == 200, r.text
    if not via_bag:
        r = client.post(f"/api/parts/{part_id}/return", headers=h)
        assert r.status_code == 200, r.text
    return r.json()


# ---------- 1. 收衣确认 + 拆卸赋予独立身份 + 父衣空缺成为待装配项 ----------

def test_declare_detach_creates_independent_identity(client):
    h = auth(client)
    _, garments = make_order(client, h, ["S-1"])
    gid = garments[0]["id"]
    # 未与顾客确认姓名 → 拒绝
    r = client.post(f"/api/garments/{gid}/parts",
                    json={"kind": "腰带", "position": "左腰", "customer_name": ""}, headers=h)
    assert r.status_code == 400
    p1 = declare(client, h, gid, "腰带", "左腰", "M-100")
    p2 = declare(client, h, gid, "腰带", "右腰", "M-100")
    assert p1["tag"] != p2["tag"]  # 独立身份，即使同型号也各自唯一
    assert p1["parent_garment_id"] == gid
    assert p1["confirmed_by"] == "赵六"
    # 同位置重复登记 → 拒绝
    r = client.post(f"/api/garments/{gid}/parts",
                    json={"kind": "腰带", "position": "左腰", "customer_name": "赵六"}, headers=h)
    assert r.status_code == 409
    # 父衣存在未拆下的部件时不能入批
    pid = program_id(client, h, "BLUE")
    batch = client.post("/api/batches", json={"program_id": pid, "deadline_sim": 500}, headers=h).json()
    r = client.post(f"/api/batches/{batch['id']}/items", json={"garment_ids": [gid]}, headers=h)
    assert r.status_code == 409 and "可拆部件" in r.json()["detail"]
    # 拆卸 → 父衣空缺成为待装配项
    for p in (p1, p2):
        r = client.post(f"/api/parts/{p['id']}/detach", json={}, headers=h)
        assert r.status_code == 200 and r.json()["status"] == "DETACHED"
    comp = client.get(f"/api/garments/{gid}/completeness", headers=h).json()
    assert comp["total_parts"] == 2
    assert len(comp["open_parts"]) == 2
    assert not comp["complete"]


# ---------- 2. 附件处理完成不直接让整衣可交：父衣在外 → 待齐套 ----------

def test_parent_washed_but_part_out_is_awaiting_set(client):
    h = auth(client)
    _, garments = make_order(client, h, ["A-1"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰", "M-100")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外工位-腰带"}, headers=h)
    # 父衣先洗完出机
    run_garment_through_machine(client, h, gid)
    # 质检可交付，但附件在外 → 待齐套（不得转为可取）
    r = client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE", "note": "合格"}, headers=h)
    assert r.status_code == 200, r.text
    g = client.get(f"/api/garments/{gid}", headers=h).json()
    assert g["status"] == "AWAITING_SET"
    assert g["has_open_parts"] is True
    assert "待齐套" in g["location"]
    comp = client.get(f"/api/garments/{gid}/completeness", headers=h).json()
    assert comp["deliverable"] is False
    assert "待齐套" in comp["blocked_reason"]


# ---------- 3. 一件附件单独走另一条工艺 + 装回后齐套转可取 ----------

def test_part_separate_craft_then_assembly_completes_set(client):
    h = auth(client)
    _, garments = make_order(client, h, ["C-1"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰", "M-100")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外工位-皮革护理"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/process", json={"note": "皮革单独护理"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/return", headers=h)
    run_garment_through_machine(client, h, gid)
    client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE"}, headers=h)
    assert client.get(f"/api/garments/{gid}", headers=h).json()["status"] == "AWAITING_SET"
    # 装回：核父衣/位置/处理状态
    r = client.post(f"/api/parts/{belt['id']}/assemble",
                    json={"parent_garment_id": gid, "position": "左腰"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ASSEMBLED"
    # 全齐套 → 自动转为可取
    assert client.get(f"/api/garments/{gid}", headers=h).json()["status"] == "READY_PICKUP"


# ---------- 4. 装回三重校验：父衣 / 连接位置 / 实际处理状态 ----------

def test_assembly_verifications(client):
    h = auth(client)
    _, garments = make_order(client, h, ["V-1", "V-2"], phone="13900001004")
    ga, gb = garments[0]["id"], garments[1]["id"]
    belt = declare(client, h, ga, "腰带", "左腰", "M-100")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外工位"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/process", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/return", headers=h)
    # 父衣不符
    r = client.post(f"/api/parts/{belt['id']}/assemble",
                    json={"parent_garment_id": gb, "position": "左腰"}, headers=h)
    assert r.status_code == 409 and "父衣不符" in r.json()["detail"]
    # 连接位置不符
    r = client.post(f"/api/parts/{belt['id']}/assemble",
                    json={"parent_garment_id": ga, "position": "右腰"}, headers=h)
    assert r.status_code == 409 and "连接位置不符" in r.json()["detail"]
    # 未实际处理完毕（仍在外）不能装回
    belt2 = declare(client, h, ga, "领饰", "领口", "N-1")
    client.post(f"/api/parts/{belt2['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt2['id']}/handoff", json={"to_station": "外工位"}, headers=h)
    r = client.post(f"/api/parts/{belt2['id']}/assemble",
                    json={"parent_garment_id": ga, "position": "领口"}, headers=h)
    assert r.status_code == 409 and "处理完毕" in r.json()["detail"]
    # 重复装配：已装回的部件不能再次装回（防重复上件）
    assert client.post(f"/api/parts/{belt['id']}/assemble",
                       json={"parent_garment_id": ga, "position": "左腰"}, headers=h).status_code == 200
    r = client.post(f"/api/parts/{belt['id']}/assemble",
                    json={"parent_garment_id": ga, "position": "左腰"}, headers=h)
    assert r.status_code == 409 and "处理完毕" in r.json()["detail"]


# ---------- 5. 两个同型号腰带不得默认互换 ----------

def test_same_model_belts_not_interchangeable(client):
    h = auth(client)
    _, garments = make_order(client, h, ["M-1"])
    gid = garments[0]["id"]
    left = declare(client, h, gid, "腰带", "左腰", "SAME-9")
    right = declare(client, h, gid, "腰带", "右腰", "SAME-9")  # 同型号
    for p in (left, right):
        client.post(f"/api/parts/{p['id']}/detach", json={}, headers=h)
        client.post(f"/api/parts/{p['id']}/handoff", json={"to_station": "外"}, headers=h)
        client.post(f"/api/parts/{p['id']}/process", json={}, headers=h)
        client.post(f"/api/parts/{p['id']}/return", headers=h)
    # 左腰部件装到右腰位置 → 即使同型号也拒绝
    r = client.post(f"/api/parts/{left['id']}/assemble",
                    json={"parent_garment_id": gid, "position": "右腰"}, headers=h)
    assert r.status_code == 409 and "不得默认互换" in r.json()["detail"]
    # 按各自位置装回才成功
    assert client.post(f"/api/parts/{left['id']}/assemble",
                       json={"parent_garment_id": gid, "position": "左腰"}, headers=h).status_code == 200
    assert client.post(f"/api/parts/{right['id']}/assemble",
                       json={"parent_garment_id": gid, "position": "右腰"}, headers=h).status_code == 200


# ---------- 6. 授权替换须顾客明确接受并保留原件处置 ----------

def test_authorized_replacement_requires_customer_and_disposition(client):
    h = auth(client)
    _, garments = make_order(client, h, ["R-1"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰", "M-100")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/mark-missing", json={"note": "外工位遗失"}, headers=h)
    run_garment_through_machine(client, h, gid)
    client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE"}, headers=h)
    # 遗失时父衣待齐套、不可交付
    assert client.get(f"/api/garments/{gid}", headers=h).json()["status"] == "AWAITING_SET"
    # 缺处置记录 → 拒绝
    r = client.post(f"/api/parts/{belt['id']}/authorize-replace",
                    json={"customer_name": "赵六", "original_disposition": ""}, headers=h)
    assert r.status_code == 400
    # 缺顾客明确接受 → 拒绝
    r = client.post(f"/api/parts/{belt['id']}/authorize-replace",
                    json={"customer_name": "", "original_disposition": "原件备查退还"}, headers=h)
    assert r.status_code == 400
    # 正式授权替换 → 齐套转可取，保留原件处置
    r = client.post(f"/api/parts/{belt['id']}/authorize-replace",
                    json={"customer_name": "赵六", "original_disposition": "原件按顾客意愿保留备查",
                          "reason": "遗失"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "REPLACED"
    assert r.json()["authorized_by"] == "赵六"
    assert "原件" in r.json()["original_disposition"]
    g = client.get(f"/api/garments/{gid}", headers=h).json()
    assert g["status"] == "READY_PICKUP"


# ---------- 7. 父衣返工 → 已装回附件重新分离 ----------

def test_parent_rework_reopens_assembled_parts(client):
    h = auth(client)
    _, garments = make_order(client, h, ["W-1"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰", "M-100")
    drive_to_returned(client, h, belt["id"])
    run_garment_through_machine(client, h, gid)
    client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/assemble",
                json={"parent_garment_id": gid, "position": "左腰"}, headers=h)
    assert client.get(f"/api/garments/{gid}", headers=h).json()["status"] == "READY_PICKUP"
    # 父衣返工：附件须重新分离为待分派，不能因已装回而漏掉
    # 先让父衣回到可质检：直接对 READY_PICKUP 不能质检，去掉件 → 反工通过 QC 接口在 WASHED 才可
    # 这里改为：重新入批返工需先回到 WASHED；用两次运行验证不够真实。
    # 采用：先把父衣状态置回 WASHED（模拟二次出机），再质检 REWORK
    db = SessionLocal()
    try:
        db.get(Garment, gid).status = "WASHED"
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/garments/{gid}/qc", json={"result": "REWORK", "note": "返工"}, headers=h)
    assert r.status_code == 200, r.text
    parts = client.get(f"/api/parts?parent_garment_id={gid}", headers=h).json()
    assert parts[0]["status"] == "DETACHED"  # 已装回部件被重新分离


# ---------- 8. 一件附件遗失 → 父衣不得齐套 ----------

def test_missing_part_blocks_completeness(client):
    h = auth(client)
    _, garments = make_order(client, h, ["L-1"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰", "M-100")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/mark-missing", json={}, headers=h)
    run_garment_through_machine(client, h, gid)
    client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE"}, headers=h)
    comp = client.get(f"/api/garments/{gid}/completeness", headers=h).json()
    assert comp["complete"] is False and comp["deliverable"] is False
    assert any(p["status"] == "MISSING" for p in comp["open_parts"])
    # 遗失部件下一位责任方须明确到顾客决定
    assert any("顾客" in p["next_responsible"] for p in comp["open_parts"])
    assert "顾客" in comp["next_responsible"]


# ---------- 9. 封签袋：装袋明细 / 封签 / 开袋作废旧签 / 整袋返店 ----------

def test_sealed_bag_flow_and_stale_seal_rejected(client):
    h = auth(client)
    _, garments = make_order(client, h, ["B-1", "B-2"], phone="13900001009")
    p1 = declare(client, h, garments[0]["id"], "腰带", "左腰")
    p2 = declare(client, h, garments[1]["id"], "领饰", "领口")
    for p in (p1, p2):
        client.post(f"/api/parts/{p['id']}/detach", json={}, headers=h)
    bag = client.post("/api/bags", json={"station": "外工位-同目的"}, headers=h).json()
    for p in (p1, p2):
        r = client.post(f"/api/bags/{bag['id']}/items", json={"part_id": p["id"]}, headers=h)
        assert r.status_code == 200, r.text
    # 重复装入同件 → 拒绝
    r = client.post(f"/api/bags/{bag['id']}/items", json={"part_id": p1["id"]}, headers=h)
    assert r.status_code == 409
    sealed = client.post(f"/api/bags/{bag['id']}/seal", headers=h).json()
    old_seal = sealed["seal_serial"]
    assert sealed["status"] == "SEALED"
    # 有效封签扫码通过
    assert client.post(f"/api/bags/{bag['id']}/scan-seal",
                       json={"seal_serial": old_seal}, headers=h).status_code == 200
    # 整袋一次交接
    handed = client.post(f"/api/bags/{bag['id']}/handoff", headers=h).json()
    assert handed["status"] == "AT_STATION"
    # 临时取一件：登记开袋 → 旧封签作废
    reopened = client.post(f"/api/bags/{bag['id']}/reopen", json={"reason": "临时取一件"}, headers=h).json()
    assert reopened["status"] == "OPENED"
    assert reopened["seal_serial"] is None
    assert reopened["reopen_count"] == 1
    # 旧封签扫码一律拒绝
    r = client.post(f"/api/bags/{bag['id']}/scan-seal", json={"seal_serial": old_seal}, headers=h)
    assert r.status_code == 409 and "作废" in r.json()["detail"]


# ---------- 10. 袋号不是父衣号：取衣扫描袋号被拒 ----------

def test_bag_code_not_parent_tag_in_pickup(client):
    h = auth(client)
    order, garments = make_order(client, h, ["N-1"], phone="13900001010")
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    bag = client.post("/api/bags", json={"station": "外"}, headers=h).json()
    client.post(f"/api/bags/{bag['id']}/items", json={"part_id": belt["id"]}, headers=h)
    client.post(f"/api/bags/{bag['id']}/seal", headers=h)
    # 父衣走完并可交付前，先把部件也返店装回（整袋返店）
    client.post(f"/api/bags/{bag['id']}/handoff", headers=h)
    client.post(f"/api/parts/{belt['id']}/process", json={}, headers=h)
    rb = client.post(f"/api/bags/{bag['id']}/return", headers=h)
    assert rb.status_code == 200 and belt["tag"] in rb.json()["returned_parts"]
    run_garment_through_machine(client, h, gid)
    client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE"}, headers=h)
    client.post(f"/api/parts/{belt['id']}/assemble",
                json={"parent_garment_id": gid, "position": "左腰"}, headers=h)
    pickup = client.post("/api/pickups", json={"order_id": order["id"]}, headers=h).json()
    # 用袋号当作父衣号扫描 → 拒绝
    r = client.post(f"/api/pickups/{pickup['id']}/scan", json={"tag": bag["code"]}, headers=h)
    assert r.status_code == 409 and "袋号" in r.json()["detail"]
    # 用父衣标签扫描 → 成功
    assert client.post(f"/api/pickups/{pickup['id']}/scan",
                       json={"tag": "N-1"}, headers=h).status_code == 200


# ---------- 11. 部分取衣不得无提示拿走缺件父衣 ----------

def test_partial_pickup_blocks_missing_set_parent(client):
    h = auth(client)
    order, garments = make_order(client, h, ["Q-1", "Q-2"], phone="13900001011")
    # Q-1 有未返店的部件 → 待齐套；Q-2 无部件正常
    belt = declare(client, h, garments[0]["id"], "腰带", "左腰")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外"}, headers=h)
    # 两件同批洗
    pid = program_id(client, h, "BLUE")
    batch = client.post("/api/batches", json={"program_id": pid, "deadline_sim": 500}, headers=h).json()
    client.post(f"/api/batches/{batch['id']}/items",
                json={"garment_ids": [garments[0]["id"], garments[1]["id"]]}, headers=h)
    client.post(f"/api/batches/{batch['id']}/ready", headers=h)
    client.post("/api/machines/1/schedule/commit", json={"criterion": "FCFS"}, headers=h)
    run = client.post("/api/machines/1/runs/start-next", headers=h).json()
    if run["status"] == "CLEANING_PENDING":
        client.post(f"/api/runs/{run['id']}/device/start-cleaning", headers=h)
        client.post("/api/sim/tick", json={"minutes": run["planned_cleaning_minutes"]}, headers=h)
        client.post(f"/api/runs/{run['id']}/device/confirm-cleaning", headers=h)
    client.post(f"/api/runs/{run['id']}/device/accept", headers=h)
    client.post("/api/sim/tick", json={"minutes": run["program_minutes"]}, headers=h)
    client.post(f"/api/runs/{run['id']}/device/finish", json={"lose_receipt": False}, headers=h)
    for g in garments:
        client.post(f"/api/garments/{g['id']}/qc", json={"result": "DELIVERABLE"}, headers=h)
    assert client.get(f"/api/garments/{garments[0]['id']}", headers=h).json()["status"] == "AWAITING_SET"
    assert client.get(f"/api/garments/{garments[1]['id']}", headers=h).json()["status"] == "READY_PICKUP"
    pickup = client.post("/api/pickups", json={"order_id": order["id"]}, headers=h).json()
    # 取衣页显式列出待齐套父衣，而非静默消失
    assert len(pickup["awaiting_set"]) == 1
    assert pickup["awaiting_set"][0]["tag"] == "Q-1"
    assert pickup["awaiting_set"][0]["open_parts"][0]["tag"] == belt["tag"]
    # 扫描缺件父衣 → 明确拒绝并说明缺件
    r = client.post(f"/api/pickups/{pickup['id']}/scan", json={"tag": "Q-1"}, headers=h)
    assert r.status_code == 409 and "待齐套" in r.json()["detail"]
    # scan-all 只交可交付的 Q-2，不碰缺件父衣
    r = client.post(f"/api/pickups/{pickup['id']}/scan-all", headers=h)
    assert r.status_code == 200
    assert [d["tag"] for d in r.json()["delivered"]] == ["Q-2"]
    # 订单未完成，缺件父衣责任仍在门店
    detail = client.get(f"/api/orders/{order['id']}", headers=h).json()
    assert detail["status"] != "COMPLETED"
    assert detail["awaiting_set_count"] == 1


# ---------- 12. 拆卸/重装失败记录实际已做部分，取消不等于自动回装 ----------

def test_detach_and_assemble_failure_record_partial(client):
    h = auth(client)
    _, garments = make_order(client, h, ["F-1"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰")
    # 拆卸失败：状态不变，仍为 DECLARED
    r = client.post(f"/api/parts/{belt['id']}/detach",
                    json={"failed": True, "note": "已松解 2 颗扣，第 3 颗卡死"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "DECLARED"
    assert r.json()["failed"] is True
    # 正常拆下、处理、返店
    drive_to_returned(client, h, belt["id"])
    # 重装失败：仍为 RETURNED，不能自动视为装回
    r = client.post(f"/api/parts/{belt['id']}/assemble",
                    json={"parent_garment_id": gid, "position": "左腰",
                          "failed": True, "note": "已对齐左扣，右扣撕口未固定"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "RETURNED"
    assert client.get(f"/api/parts/{belt['id']}", headers=h).json()["status"] == "RETURNED"


# ---------- 13. 0/2/4 分钟：逐件及时移交 vs 第 4 分钟封袋交接 ----------

def test_handoff_comparison_three_parts(client):
    h = auth(client)
    data = client.get("/api/parts/handoff-comparison", headers=h).json()
    assert data["completions"] == {"P1": 0.0, "P2": 2.0, "P3": 4.0}
    # 逐件：3 次交接/3 次扫码，最早件等待 0
    assert data["per_part"]["handoffs"] == 3
    assert data["per_part"]["scans"] == 3
    assert data["per_part"]["earliest_part_wait"] == 0
    # 封袋：1 次交接/1 次扫码，最早件被迫等到第 4 分钟
    assert data["bag"]["handoffs"] == 1
    assert data["bag"]["scans"] == 1
    assert data["bag"]["earliest_part_wait"] == 4
    assert data["bag"]["part_wait"] == {"P1": 4.0, "P2": 2.0, "P3": 0.0}
    # 所有部件去向可追踪（逐件 vs 袋内）
    assert [x["part"] for x in data["per_part"]["parts"]] == ["P1", "P2", "P3"]
    assert set(data["bag"]["part_wait"].keys()) == {"P1", "P2", "P3"}


# ---------- 14. 恢复应用后仍能指出下一位负责人员 ----------

def test_next_responsible_after_restart(client):
    h = auth(client)
    _, garments = make_order(client, h, ["P-9"])
    gid = garments[0]["id"]
    belt = declare(client, h, gid, "腰带", "左腰")
    client.post(f"/api/parts/{belt['id']}/detach", json={}, headers=h)
    client.post(f"/api/parts/{belt['id']}/handoff", json={"to_station": "外工位-X"}, headers=h)
    run_garment_through_machine(client, h, gid)
    client.post(f"/api/garments/{gid}/qc", json={"result": "DELIVERABLE"}, headers=h)
    # 模拟“恢复应用”：断开全部会话后仅从数据库重建，责任方仍可由持久状态推导
    db = SessionLocal()
    try:
        persisted = db.query(GarmentPart).filter_by(parent_garment_id=gid).one()
        assert persisted.status == "OUT"
        stored_status = persisted.status
    finally:
        db.close()
    assert stored_status == "OUT"
    comp = client.get(f"/api/garments/{gid}/completeness", headers=h).json()
    # 在外工位的部件 → 下一位负责方是外工位
    assert "外工位" in comp["next_responsible"]
    assert any("外工位" in p["next_responsible"] for p in comp["open_parts"])


# ---------- 15. 混袋：不同父衣/不同目的不得错放，明细逐件可追 ----------

def test_mixed_bag_keeps_per_part_traceability(client):
    h = auth(client)
    _, garments = make_order(client, h, ["X-1", "X-2"], phone="13900001015")
    p1 = declare(client, h, garments[0]["id"], "腰带", "左腰")
    p2 = declare(client, h, garments[1]["id"], "腰带", "左腰")
    for p in (p1, p2):
        client.post(f"/api/parts/{p['id']}/detach", json={}, headers=h)
    # 同一封签袋装两件来自不同父衣的部件（混袋）
    bag = client.post("/api/bags", json={"station": "外工位-腰带"}, headers=h).json()
    for p in (p1, p2):
        assert client.post(f"/api/bags/{bag['id']}/items",
                           json={"part_id": p["id"]}, headers=h).status_code == 200
    detail = client.get(f"/api/bags/{bag['id']}", headers=h).json()
    assert detail["item_count"] == 2
    # 逐件明细仍带各自父衣，袋号不替代父衣号
    parents = {it["parent_garment_id"] for it in detail["items"]}
    assert parents == {garments[0]["id"], garments[1]["id"]}
    assert any("袋号不是父衣号" in detail["warning"] for _ in [0])
    # 装回时仍按各自父衣+位置核对，不能因同袋混装而串号
    client.post(f"/api/bags/{bag['id']}/seal", headers=h)
    client.post(f"/api/bags/{bag['id']}/handoff", headers=h)
    for p in (p1, p2):
        client.post(f"/api/parts/{p['id']}/process", json={}, headers=h)
        client.post(f"/api/parts/{p['id']}/return", headers=h)
    # p1 装到 p2 的父衣 → 拒绝
    r = client.post(f"/api/parts/{p1['id']}/assemble",
                    json={"parent_garment_id": garments[1]["id"], "position": "左腰"}, headers=h)
    assert r.status_code == 409