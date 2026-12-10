# DocBrain · 企业级智能文档处理 Agent 平台

按《DocBrain PRD & SRS V1.0》第 5 章整体架构、第 6 章功能清单落地的 **Phase 1 全量实现，并补齐 Phase 1+ 执行内核**。后端为 FastAPI 分层单体 + Celery 异步任务，前端为 Next.js 14 App Router，OCR 使用 PaddleOCR 真实推理，文档解析、信息抽取、模板生成、工作流编排、配额成本、审计与权限全部可用。

- 后端：Python 3.12 / FastAPI / SQLAlchemy 2.0 async / PostgreSQL 16（测试用 SQLite）/ Alembic / Celery + Redis
- 执行内核：静态计划编译 + 条件 DAG + 步骤级 checkpoint / 重试 / 恢复 / 单步重跑 / 取消 + 执行租约/心跳（防僵尸任务与重复投递双写）+ 持久化事件流（SSE）
- 前端：Next.js 14.2 / React 18 / TypeScript / Tailwind CSS 3 / 自研 shadcn 风格组件
- 存储：MinIO（S3 兼容）或本地卷，写入时 AES-256-GCM 加密
- OCR：PaddleOCR（兼容 2.x `ocr` 与 3.x `predict` 两代 API），未安装时自动降级 mock
- 版面分析：可选的 DocLayout-YOLO ONNX（CPU 约 0.4 秒/页），用于剔除表格噪声行；模型缺失时自动回退纯几何算法

> 说明：默认链路是确定性流水线（Parser → OCR → IE → Generator → CostOptimizer），每个阶段只对上下文做一次变换，没有“下一步选谁”的决策权，因此**不引入 LangChain / LangGraph**。在此之上有一层可关闭的 **Agent 模式**（`AGENT_ENABLED=false` 默认）：在 `ocr` 之后插入 `route`（LLM 判文档类型 → 选抽取 schema）、在 `extract` 之后插入 `review`（确定性校验 + LLM 复核，不通过则回退重跑，最多 2 轮）。两个决策都走标准 function calling（`set_document_type` / `submit_review`），LLM 只填结构化参数，执行仍是同一份静态计划；LLM 不可用时自动降级为纯规则。详见 `docs/AGENT_MODE.md`。语义能力仍只保留 `backend/app/engines/llm/provider.py` 一个 OpenAI 兼容直连口子（默认关闭）。

---

## 1. 目录结构

```
DocBrain_PRD_SRS/
├─ backend/                 # FastAPI 服务
│  ├─ app/
│  │  ├─ api/v1/            # auth/users/documents/tasks/templates/workflows/runs/rules/usage/admin/health
│  │  ├─ agents/            # 两个真 Agent：router（判类型）/ reviewer（判可用），走 function calling
│  │  ├─ runtime/           # 计划编译、执行引擎、阶段实现、上下文快照、状态判定、事件存储
│  │  ├─ engines/           # parsers / ocr / ie / generation / cost / llm
│  │  ├─ services/          # 业务服务层（文档、任务、模板、工作流、执行记录、版本、规则、用量、审计）
│  │  ├─ core/              # config / errors / logging + security/（加密、限流、外呼校验、文件守卫）+ infra/（存储、缓存、队列）
│  │  ├─ db/                # 模型与会话
│  │  └─ workers/           # Celery App 与任务
│  ├─ alembic/              # 迁移（0001 初始结构、0002 执行内核与版本/规则/用量事件、0003 执行租约字段）
│  ├─ scripts/smoke_ocr.py  # OCR 真实识别冒烟脚本
│  └─ tests/                # pytest 用例（执行内核 / 安全 / 工作流 / 业务）
├─ frontend/                # Next.js 前端
│  └─ src/
│     ├─ app/(app)/         # dashboard / documents / templates / tasks / runs / workflows / rules / admin / settings
│     ├─ components/        # app-shell、执行面板、版本文档、模板版本、UI 基础件
│     └─ lib/               # api 客户端、run-store（SSE 状态）、类型、工具函数
├─ deploy/                  # Dockerfile.api / Dockerfile.web / nginx / env.docker
├─ docker-compose.yml
├─ docs/需求映射.md / AGENT_MODE.md / 评测集搭建指南.md
└─ .env.example
```

---

## 2. 本地快速开始（Windows / Linux 均可）

### 2.1 后端

```powershell
cd backend
uv sync --python 3.12 --extra dev           # 只跑解析/模板时可跳过 OCR
uv sync --python 3.12 --extra dev --extra ocr --extra layout   # 真实 OCR + 版面分析
copy ..\.env.example .env                   # 修改 DATABASE_URL / SECRET_KEY / ENCRYPTION_KEY
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

没有 PostgreSQL 时可以先跑 SQLite（功能完整，仅并发能力受限）：

```powershell
$env:DATABASE_URL='sqlite+aiosqlite:///./docbrain.db'
$env:TASK_MODE='inline'      # 进程内线程执行，无需 Redis
$env:OCR_ENGINE='mock'       # 或 paddle（需安装 ocr extra）
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000
```

接口文档：<http://127.0.0.1:8000/docs>，健康检查：<http://127.0.0.1:8000/health>。

首个注册用户会自动成为管理员；之后注册的账号默认为普通用户，可在「系统管理 → 用户管理」调整角色。

### 2.2 前端

```powershell
cd frontend
npm install
npm run dev        # http://localhost:3000，/api 自动代理到 127.0.0.1:8000
```

生产构建：

```powershell
npm run build
npm start
```

API 代理目标可用 `API_PROXY_TARGET` 覆盖（见 `next.config.mjs`）。

### 2.3 可选：真实 OCR 验证

```powershell
cd backend
uv run python scripts/make_samples.py      # 生成合同 Word 与扫描件 PNG
uv run python scripts/smoke_ocr.py         # 直接验证 Provider 识别效果
```

首次运行会自动下载 PP-OCRv4 检测/识别模型。已在本机实测（PaddleOCR 2.10 + paddlepaddle 2.6.2，CPU）：

```
engine=paddleocr lines=3 avg_conf=0.988
  [0.997] DocBrain合同编号HT-2026-0001
  [0.979] 甲方：重庆某某科技有限公司
  [0.987] 金额：￥128,000.00日期：2026-11-28
```

> 版本约束：`paddleocr 2.x` 的推理模型与 `paddlepaddle 3.x` 的 oneDNN 内核不兼容（会报 `OneDnnContext does not have the input Filter`），因此 `pyproject.toml` 已把 `paddlepaddle` 固定为 `2.6.2`、`protobuf<4`；Provider 内部会在导入前设置 `PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python`，无需手动配置环境变量。若需要 3.x 模型链路，请整体升级到 `paddleocr>=3` 并验证 `predict` 分支。

### 2.4 可选：轻量版面分析

```powershell
cd backend
uv sync --python 3.12 --extra dev --extra ocr --extra layout
uv run python scripts/fetch_doclayout_model.py    # 下载约 72MB ONNX 模型，带 SHA-256 校验
```

模型放在 `backend/models/`（不入库）。`LAYOUT_ENABLED=true` 时，OCR 阶段会自动检测页面区域，表格重建只剔除标题/表题/页眉页脚等明确非表格行；模型或依赖缺失时自动回退，不中断主链路。评测时加 `--layout` 可复现版面增强结果。

---

## 3. Docker 部署（由你在虚拟机执行）

> 本仓库只提供编排文件，不含任何自动 `docker` 操作。请在装有 Docker 的机器上执行下面的命令。

```bash
cp deploy/env.docker deploy/env.docker.local   # 按需修改密钥；或直接改 deploy/env.docker
# 生产务必替换 SECRET_KEY / ENCRYPTION_KEY（openssl rand -hex 32）

docker compose build
docker compose up -d
docker compose ps
```

启动后入口为 `http://<虚拟机IP>/`（Nginx 80 端口）。评测集搭建见 `docs/评测集搭建指南.md`：

- `/` → Next.js（web:3000）
- `/api/` → FastAPI（api:8000），SSE 已关闭缓冲，长连接可用
- `/health` → 后端健康检查
- 3000 / 8000 端口同时保留，便于直连调试；5432、6379 默认暴露给宿主，生产建议删除对应 `ports`

服务组成：

| 服务 | 作用 | 说明 |
| --- | --- | --- |
| postgres | PostgreSQL 16 | 数据卷 `pgdata`，启动健康检查通过后 api 才启动 |
| redis | Redis 7 | Celery broker + 进度缓存 |
| api | FastAPI | 启动时先执行 `alembic upgrade head` |
| worker | Celery Worker | `-Q high,default,low`，并发数由 `WORKER_CONCURRENCY` 控制 |
| beat | Celery Beat | 每分钟轮询定时任务，每日 03:10 清理软删除数据 |
| web | Next.js standalone | 构建期注入 `API_PROXY_TARGET=http://api:8000` |
| nginx | 反向代理 | 客户端上传上限 60MB，与后端 50MB 限制匹配 |
| minio | 可选对象存储 | 默认走本地卷；`docker compose --profile s3 up -d` 启用 |

启用 MinIO：把 `deploy/env.docker` 中 `S3_ENDPOINT` 改为 `minio:9000`，再执行 `docker compose --profile s3 up -d`。不装 OCR 可用 `WITH_OCR=0 docker compose build api worker beat`。

> 若部署环境已有外部 MinIO（`<minio-host>:9000`），不要再启动 compose 的 `s3` profile，避免 9000 端口冲突；直接把 `S3_ENDPOINT` 指向现有地址并填写对应的 `S3_ACCESS_KEY` / `S3_SECRET_KEY`。同理，若已有 PostgreSQL / Redis，可只用 `docker compose up -d api worker beat web nginx`，并把 `DATABASE_URL` / `REDIS_URL` 指向外部实例；数据库需提前创建 `docbrain` 库并执行 `alembic upgrade head`。

---

## 4. 功能与接口速览

| 能力 | 主要接口 |
| --- | --- |
| 注册 / 登录 / 刷新 / 改密 / 登出 | `POST /api/v1/auth/register|login|refresh|password/change|logout` |
| 文档上传（单/批量）、列表、详情、软删除 | `POST /api/v1/documents/upload`、`/upload-batch`；`GET /documents`；`GET|PATCH|DELETE /documents/{id}` |
| 在线预览与导出 | `GET /documents/{id}/content`、`/download`、`/export?format=json|csv|xlsx` |
| 重新处理 | `POST /documents/{id}/reprocess` |
| 任务列表 / 重试 / 结果下载 / SSE 进度 | `GET /tasks`、`POST /tasks/{id}/retry`、`GET /tasks/{id}/result`、`GET /tasks/{id}/events` |
| 统一执行记录（步骤 / 事件 / 恢复 / 单步重跑 / 取消 / 结果下载） | `GET /runs`、`GET /runs/{id}`、`GET /runs/{id}/events`（SSE）、`POST /runs/{id}/resume|retry|cancel`、`GET /runs/{id}/result` |
| 文档结果版本（列表 / 快照 / 对比） | `GET /documents/{id}/versions`、`/versions/{version}`、`/versions/compare?left=&right=` |
| 模板（Word / Excel / PDF 结构） | `POST|GET /templates`、`PATCH /templates/{id}`、`/preview`、`/generate`、`/generate-batch` |
| 模板版本（列表 / 快照 / 恢复） | `GET /templates/{id}/versions`、`/versions/{version}`、`POST /templates/{id}/versions/{version}/restore` |
| 自定义抽取规则（文档工程师+） | `GET|POST /rules`、`PATCH|DELETE /rules/{id}` |
| 工作流编排 / 运行 / 监控 | `POST|GET /workflows`、`PATCH /workflows/{id}`、`POST /workflows/{id}/run`、`GET /workflows/runs` |
| 定时任务 | `POST|GET /schedules`、`PATCH /schedules/{id}?is_active=`、`POST /schedules/poll` |
| 用量 / 成本报表 / 配额 | `GET /usage/me|users|report|quotas`、`PUT /usage/quotas` |
| 用户管理 / 审计 / 平台统计 / 清理 | `GET|PATCH /admin/users`、`GET /admin/audit-logs`、`GET /admin/stats`、`POST /admin/purge` |
| API Key | `GET|POST /users/api-keys`、`DELETE /users/api-keys/{id}` |

鉴权：`Authorization: Bearer <access_token>`；对外集成可用 `X-API-Key: dbs_xxx`（普通用户需管理员升级为文档工程师后开放）。

---

## 5. 关键实现口径

- **执行内核**：任务/工作流先编译为可校验 DAG（`runtime/plan.py`），OCR 与生成按 `ocr_required` / `template_available` 条件在运行时跳过；每个步骤持久化状态、attempts、耗时、checkpoint 与输出，失败按指数退避重试，支持从断点恢复、单步重跑（重置下游）、取消，以及带 `Last-Event-ID` 的 SSE 事件流。生成结果按 `PipelineRun` 记录，文件路径、管线版本、配置哈希可追溯。
- **结果版本**：文档处理成功生成 `DocumentVersion` 快照（文本、实体、字段、表格、成本、模型版本），前端可查看快照并对比两版的字段/文本/实体/表格差异。模板每次结构或变量变更生成 `TemplateVersion` 快照，可一键恢复（恢复动作本身生成新版本）。
- **自定义抽取规则**：按文档类型过滤，支持 `i/m/s/x` 标志、捕获组与优先级；服务端校验 flags/捕获组、拒绝嵌套量词回溯风险，单规则最多扫描 20 万字符、返回 50 个匹配，单个用户最多装载 50 条启用规则。
- **软删除**：`deleted_at` 置位，7 天后由 Celery Beat 物理清理，期间列表与详情均不再返回该文档。
- **文件加密**：AES-256-GCM，密文带 `DBENC1` magic；解密兼容历史明文文件，迁移无需重写数据。生成文件同样加密落盘。
- **上传防护**：扩展名 + MIME 双校验、大小限制、EICAR/ClamAV 扫描、zip 炸弹（条目/总量/压缩比/加密包）与图片像素炸弹检查。
- **OCR 触发**：PDF 文本层占比低于 `OCR_MIN_TEXT_RATIO` 时按页渲染图像（`OCR_IMAGE_DPI`）再识别；扫描件图片直接识别；`OCR_MAX_PAGES` 限制单文档页数。
- **OCR 图像增强**：灰度、自动对比度、中值去噪、USM 锐化、投影法纠偏、小图放大后才送入模型。
- **表格**：PDF 原生表格优先；扫描件按 OCR 文本框做行列聚类重建，可选版面模型剔除标题/表题等噪声行。
- **信息抽取**：正则 NER（金额/日期/公司/人名/电话/邮箱/身份证/统一社会信用代码/地址/比例）+ 发票/合同/简历字段规则 + 关键词加权分类 + CJK 2-4gram 关键词 + 抽取式摘要。
- **生成**：Word 走 docxtpl（Jinja `SandboxedEnvironment`），Excel 走 openpyxl 并自动还原数字类型，PDF 走 reportlab（内置 `STSong-Light` 中文字体），变量统一 `${x}` / `{{x}}`；导出与 Excel 生成会中和 `= + - @` 等公式注入前缀，模板预览有渲染超时。
- **任务优先级**：priority 0-3 → high，4-6 → default，7-9 → low；执行步骤自动重试，指数退避。
- **额度优先级**：用户月度 > 用户长期 > 部门 > 全局默认；使用达 80% 触发审计 + Webhook 告警，2 小时内去重。用量事件按 `run:{id}:success|failed` 幂等写入，成本用 `Decimal` 存储；失败仅作审计（cost=0），重试产生的资源消耗不由用户承担，用户只为最终成功交付付一次费。
- **成本**：`页数 × COST_PER_PAGE`，OCR 页按 0.6 单价系数折算，结果写入文档 `meta.cost` 并可导出。
- **限流与防爆破**：接口 100 次/分（Redis，缺失时内存降级）；登录失败 5 次锁定 15 分钟。
- **外呼安全**：Webhook 默认拒绝内网/回环/保留地址与重定向（`WEBHOOK_ALLOW_PRIVATE` 可显式放开），超时 5 秒。
- **审计**：登录、上传、删除、OCR 修正、模板/工作流变更、配额调整、API Key 创建与吊销、执行恢复/重跑/取消、清理任务全部落库。

---

## 6. 质量与验证

```powershell
# 后端
cd backend
$env:DATABASE_URL='sqlite+aiosqlite:///./tmp_test.db'
uv run pytest -q                 # 71 passed
uv run ruff check app tests      # All checks passed
uv run alembic upgrade head      # 迁移可执行
uv run alembic check             # No new upgrade operations detected

# 端到端接口冒烟（自动建临时库、起服务、跑完 7 个场景后退出）
pwsh -File scripts/api_smoke.ps1

# 前端
cd frontend
npx tsc --noEmit                 # 类型检查通过
npm run build                    # 生产构建（建议 Node 20/22 LTS）
```

本机实测结果（2026-11-29）：

- 后端 71 个用例通过（含执行内核恢复/单步重跑、工作流 pipeline run 关联与结果下载、规则 flags 与回溯防护、版本快照、安全用例、Agent 路由/评审/回退，以及租约抢占、上下文隔离、schema 校验、错误脱敏、计费幂等等加固用例），ruff 无告警。
- 前端 `tsc --noEmit` 通过；生产构建 17 个路由全部通过（Node 22.23 LTS），新增 `/runs`、`/runs/[id]`、`/rules` 页面与任务/文档/工作流内的执行面板、文档版本对比、模板版本恢复。
- 浏览器冒烟：注册 → 上传合同 DOCX 自动处理（解析/抽取/跳过 OCR 与生成）→ 执行记录 SSE 事件与历史回放 → 失败 run 恢复 → 工作流运行关联 → 模板生成与结果下载 → 文档版本对比 → 抽取规则创建。
- 说明：本机 Node 24 下 `next build/dev` 会出现编译挂起（Next 14.2 + Node 24 组合），Node 22.23 正常；建议使用 Node 20/22 LTS。

---

## 7. 已知限制（Phase 1 范围内）

- `.doc` / `.xls` 旧版二进制格式不做转换，直接返回格式诊断错误，请另存为 `.docx` / `.xlsx`。
- 前端文档预览支持 PDF 与图片；Word / Excel 走下载，结构化结果在详情页查看。
- 普通用户不开放 API Key（权限矩阵约束），需要管理员提升角色。
- OCR 首次识别会下载模型，离线环境需预先准备模型目录。
- 定时任务的 `watch_dir` 强制限制在本地存储 `inbox` 目录内，避免任意路径扫描。
- 执行内核为进程内线程执行步骤（解析/OCR 等 CPU 密集操作），超时后线程不可强制终止，但每次重试在隔离的 ctx 副本上运行、成功才合并，不会污染主线。
- 同一 run 的并发安全由**执行租约**保证：抢占用带条件的原子 UPDATE，心跳默认每 20 秒续约、租约 TTL 120 秒，只有真正过期（僵尸）才会被其他 worker 接管；跨机部署无需额外保证单 worker 领取。
- 旧版本产生的任务/工作流运行没有 `PipelineRun` 记录时，前端执行面板会提示「历史数据」，原有任务进度接口仍可用。

后续 Phase 2/3 的接口位已预留：批量模板套打增强、跨文档知识库检索等，均可在现有 `services` / `engines` 层扩展而不改动 API 契约。

---

## 8. 许可证

本项目采用 [Apache License 2.0](./LICENSE) 开源。第三方依赖（PaddleOCR、DocLayout-YOLO 等）各自的许可证随其分发，使用时请遵守对应条款。

