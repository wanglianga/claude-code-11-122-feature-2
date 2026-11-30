# 门店洗护管理系统（虚构演示）

Vue 3 + FastAPI + PostgreSQL 的门店洗护应用，覆盖 **收衣 → 顾客确认 → 机台与排程 → 质检 → 取衣** 全流程。

> ⚠️ 本系统中的织物（云绒/星麻/幻丝/雾棉）、洗护程序（蓝程序/浅色程序/柔护程序/强净程序）、
> 设备（XY-01 星云洗护机）与清机规则**全部为虚构的本地模拟规则**，仅用于业务逻辑演示，
> **不构成任何真实化学处理或洗护建议**。污渍处理效果在系统中一律记为“预估”，不能写成保证。

## 核心规则

- **每件衣物**：独立标签（全店唯一，重复拒绝）、所属订单、外观照片、原有破损记录、已批准程序。
- **数量固定**：收衣数量经顾客确认后固定；新增件/撤件只登记变更申请，双方确认后才生效，不直接改原清单。
- **程序锁定**：程序经顾客批准后不能直接改动；改动须发起“程序变更”并经顾客再次确认。
- **洗衣批**：批次就绪后成员与程序固定，系统不自动合并洗衣批；开机前逐件核实“已批准且未被别批占用”。
- **机台模拟端**：设备实际接收后衣物才记入机内；清机需设备确认、中断须重新清机；结束回执 ≠ 已质检；
  回执丢失时衣物滞留机内，不能质检、不能开下一批，需请求重发回执。
- **排程**：一台设备 + 按前后程序确定的清机表。可选“先到先做”或“期限内调序少清机”，
  只调顺序、绝不替顾客改方案；显示各批开始/完成/清机/顾客等待。
- **质检**：逐件记录 可交付 / 返工 / 待顾客决定；返工件回到待入批。
- **取衣**：可一次领全部已就绪衣物，也可明确领部分；扫描交付只减少实际领走的件，
  余件仍由门店负责；同一衣物并发交付由数据库唯一约束兜底，只有一人成功。
- **订单追踪**：展开每件的当前位置、质量状态、批准依据（程序/批准人/时刻）与仍未完成的责任；
  订单“完成”只能由“无未完成责任”推导，不能人工掩盖少件。

## 一键启动（Docker Compose）

```bash
docker compose up --build
```

- 前端：http://localhost:8080
- 后端 API / OpenAPI 文档：http://localhost:8000/docs

## 本地开发启动

需要容器内预装的 Python 3.12、Node 22、PostgreSQL（127.0.0.1:5432，库/用户/密码 `ccdev`）。

```bash
# 后端（端口 8000）
cd backend
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 前端（端口 5173，已配置 /api 代理到 8000）
cd frontend
npm install
npm run dev
```

打开 http://localhost:5173 。首次启动自动建表并写入种子数据（账号/虚构程序/清机表/设备）。

## 测试账号

| 账号 | 密码 | 角色 |
| --- | --- | --- |
| admin | admin123 | 店长·管理员（全权限） |
| intake | intake123 | 收衣员（收衣/确认/变更） |
| operator | operator123 | 机台员（批次/排程/设备模拟端） |
| qc | qc123 | 质检员 |
| clerk | clerk123 | 取衣员 |

## 验证方式（以下均为实际执行过的验证）

### 1. 自动化场景测试（11 项全部通过）

```bash
cd backend
.venv/bin/python -m pytest tests/ -q
```

覆盖题目要求的全部验证点：

| 场景 | 测试 |
| --- | --- |
| 衣物标签重复 | `test_duplicate_tag_rejected`（409，标签唯一） |
| 数量确认后固定、新增/撤件双方确认 | `test_count_fixed_and_changes_need_both_sides` |
| 程序批准后改动 | `test_program_locked_after_approval`（直接改 409；变更+再确认生效） |
| 清机中断 | `test_cleaning_interruption_must_restart`（中断后须重新清机，不足时拒绝确认） |
| 结束回执丢失 | `test_lost_receipt_blocks_qc_and_next_batch`（滞留机内、禁质检、禁开下一批、重发后恢复） |
| 少件取衣 | `test_partial_pickup_keeps_responsibility`（订单不完成，余件责任在门店） |
| 两人同时交付同件 | `test_double_delivery_rejected_sequential` + `test_double_delivery_rejected_concurrent`（真实并发，仅一人成功） |
| AB/BA 调度数学 | `test_ab_ba_schedule_math`（FCFS：A T+6/B T+17；少清机：B T+6/A T+12，两路均 ≤T+20） |
| 开机核实 | `test_batch_and_start_verification`（未批准拒入批、一件不可入两批、就绪后成员固定） |
| 订单责任展开 | `test_order_detail_shows_responsibility`（位置/质量/批准依据/责任/事件流水） |

### 2. 端到端冒烟（curl 实际执行）

后端启动后执行了完整链路：登录 → 载入演示场景 → 两种准则预览 → 提交排程 → 设备模拟端
（接收/走钟/回执）→ 质检 → 扫描交付。实测输出：

- FCFS(AB)：A 完成 T+6、B 完成 T+17，总清机 5 分钟，顾客等待 6′/17′；
- MIN_CLEANING(BA)：B 完成 T+6、A 完成 T+12，总清机 0 分钟，顾客等待 6′/12′；
- 交付订单 1 的唯一衣物后订单状态变为 COMPLETED，订单 2 仍有 1 件未完成责任。

### 3. 前端构建与代理

`npm run build` 构建通过；`npm run dev` 下页面与 `/api` 代理实测可用。

### 4. 界面操作演示路径（题目样例 A/B 批）

1. 用 `operator/operator123` 登录 → 「机台与排程」→「载入题目样例 A/B 批」
   （A 蓝程序较早接收、B 浅色程序，各运行 6 分钟，承诺 T+20 前完成）。
2. 分别选择「先到先做」与「期限内调序少清机」点「预览」，对比上表数字。
3. 选定准则「提交排程」→「启动下一批」（开机核实）→ 在设备模拟端按需
   「开始清机/确认清机完成/设备接收装载」，用「+1′/+5′/自动走钟」推进虚拟时钟，
   「程序结束，发送回执」完成批次；也可「模拟清机中断」「模拟回执丢失」验证异常路径。
4. 「质检」页逐件记录结论；「取衣」页开取衣单扫描交付（可部分领取）；
   「订单追踪」页展开任意订单查看每件位置/质量/批准依据/责任与事件流水。

## 目录结构

```
backend/            FastAPI 后端
  app/models.py     数据模型（订单/衣物/批次/机台运行/质检/取衣/事件…）
  app/scheduler.py  排程（FCFS / 期限内调序少清机）
  app/machine_service.py  机台运行状态机（本地设备模拟端）
  app/routers/      收衣/确认/批次/机台/质检/取衣/演示 API
  tests/            11 项场景测试
frontend/           Vue 3 + Element Plus 前端（五大界面 + 设备模拟面板）
docker-compose.yml  一键启动（db + backend + frontend）
```
