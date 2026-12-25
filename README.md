# 页流 DocFlow

一个面向 PDF 与复杂文档的多供应商识别工作台：用户在统一界面中选择 **MinerU** 或 **PaddleOCR**，再选择具体的识别类型和模型，异步提交任务，并查看 / 下载 Markdown、结构化 JSON、纯文本与图片产物。

> 在线站点：<https://document.20030713.xyz>
> 公开仓库仅包含源代码，不包含任何真实 API Key、会话密钥、管理员密码或服务器配置。

## 功能概览

- **登录后才能使用**：邮箱 + 密码注册 / 登录，HttpOnly 会话 Cookie，服务端会话撤销，密码与登录限速。
- **完整的账户基础功能**：个人资料、修改密码、登录会话管理、退出其他设备、账户数据概览、删除账户与个人文件。
- **供应商 → 识别功能 → 模型** 三级选择：
  - **MinerU 精准解析**：`MinerU VLM`、`MinerU Pipeline`、`MinerU-HTML`，支持 PDF、图片、Office 与 HTML，输出 Markdown / JSON，并可附带 DOCX、HTML、LaTeX。
  - **MinerU Agent 轻量解析**：免 Token、单文件 ≤ 10 MB、≤ 20 页，固定轻量 Pipeline。
  - **PaddleOCR 文档解析**：`PP-StructureV3`、`PaddleOCR-VL-1.8`、`1.6`、`1.5` 与初代 VL，支持版面、公式、表格、图表、印章识别与 Markdown / JSON 输出。
  - **Word 导出**：MinerU 精准解析可直接获取官方 DOCX；PaddleOCR 文档解析可选择由本站根据识别结果生成可编辑 DOCX。
  - **PaddleOCR 通用 OCR**：`PP-OCRv6`、`PP-OCRv5`、`PP-OCRv5-latin`，返回识别文本、置信度与可视化图片。
- **统一任务系统**：异步提交、实时进度轮询（列表与详情页支持活跃任务自动刷新）、取消任务、失败/取消任务一键重新提交、已成功任务按需生成 Word（`.docx`）、Markdown HTML 表格自动渲染与源码视图、失败原因、历史记录、分页 / 搜索 / 状态筛选、结果资源鉴权下载。
- **管理后台**：站点数据总览（聚合统计与 14 天趋势）、每日额度与用量看板（供应商配置保存后联动刷新）、供应商分布、模型调用统计、用户管理（手动创建用户、角色切换、密码重置与启停账户）、全站任务、带操作者信息的分页审计日志。
- **供应商配置热更新**：管理员可在后台修改 Base URL、启停供应商、逐模型启停、更新 API Key / Token、配置 PaddleOCR 手动每日额度并测试连通性与鉴权。密钥使用服务端主密钥加密保存，接口只返回掩码。
- **文档工具箱（PDF 编辑 + 图片识别）**：
  - 服务端使用 pypdfium2 串行安全渲染真实 PDF 页面；浏览器按视口懒加载、并发限流并自动重试，按用户权限隔离且 24 小时后过期。
  - 拆分：直接点击页面之间的位置插入或取消剪刀分隔线，也可按每 N 页或逐页快速分隔。
  - 裁切：在真实页面画布上拖动裁切框，通过 8 个边角手柄调整范围，毫米参数实时同步。
  - 旋转 / 提取 / 删除：点击页面缩略图选择，实时显示旋转方向、输出顺序和删除标记。
  - 页面整理：支持拖拽卡片重排、逐页旋转、删除、反转顺序与插入空白页。
  - 所有 PDF 操作都在服务器本地完成，结果纳入用户任务记录、权限校验和下载体系。
  - 图片识别与文字提取：在同一个工具箱中上传 PNG / JPG / WEBP / BMP / TIF 或 PDF（支持 `Ctrl+V` 直接粘贴截图），按“文字提取 / 文档结构识别 / 转 Word”选择 MinerU 或 PaddleOCR 对应模型，批量最多 5 个文件并生成独立任务。

## 技术栈

- **后端**：Python 3.12、FastAPI、SQLAlchemy 2、SQLite（WAL）、httpx、cryptography、pypdf、pypdfium2、Pillow、python-docx
- **前端**：React 18、TypeScript、Vite、React Router、React Markdown、remark-gfm、KaTeX、Lucide
- **部署**：多阶段 Docker 构建、Docker Compose、1Panel + OpenResty 反向代理

## 目录结构

```text
app/
  main.py                 FastAPI 入口、安全响应头、SPA 托管
  config.py               环境变量与运行配置
  models.py               Users / Sessions / Providers / Jobs / Audit
  catalog.py              供应商、识别功能、模型及参数元数据
  security.py             scrypt 密码哈希、会话令牌、Fernet 加密
  bootstrap.py            首次启动管理员、供应商配置与站点设置初始化
  routers/
    auth.py account.py catalog.py jobs.py admin.py pdf.py
  services/
    job_runner.py         持久化任务调度、恢复与轮询
    result_parser.py      MinerU ZIP / Agent Markdown / Paddle JSON 归一化
    pdf_tools.py          合并、拆分、裁切、旋转、提取、删除与页面整理
    docx_export.py        Markdown / 识别结果导出为可编辑 DOCX
    quota.py              供应商免费额度与站内用量查询
    providers/
      mineru.py paddle.py 供应商协议适配器
frontend/                 React 单页应用
tests/                    后端 API 自动化测试
Dockerfile                Node 构建 + Python 运行时多阶段镜像
docker-compose.example.yml
.env.example              仅包含占位符的环境变量模板
```


## 安全设计

- 密码使用随机盐 `scrypt`（N=16384, r=8, p=1, 64 字节摘要）保存，不保存明文。
- 登录成功后生成 256 位随机会话令牌，仅 Cookie 持有；数据库只保存 SHA-256 摘要。
- 会话 Cookie 为 `HttpOnly`、`SameSite=Lax`，生产环境自动启用 `Secure`。
- 所有已登录写操作（包括账户、任务、PDF 检查与全部管理后台写接口）均要求会话绑定的 `X-CSRF-Token`，并使用恒定时间比较。
- 供应商 API Key 使用由 `APP_SECRET_KEY` 派生的 Fernet 主密钥加密，管理接口永不明文返回。
- 上传文件按任务隔离；结果资源、下载与任务详情均检查所有者或管理员权限；任务结果资源响应附带 `Content-Security-Policy: default-src 'none'; sandbox` 且 SVG 强制附件下载，防止跨站脚本风险。
- ZIP 结果采用路径穿越检查、文件数与解压后总大小限制，并采用原子写入；DOCX 本地图片嵌入严格限制在任务资源目录内；上传限制同时校验扩展名、大小、PDF 签名、加密状态与页数。
- 登录按账户与 IP 双维度失败限速、注册限速、同时活跃任务数限制、管理员账户停用/降权保护、定期清理过期会话与过期预览缓存，以及完整操作审计。

> `APP_SECRET_KEY` 一旦上线不要随意更换，否则数据库中已加密的供应商密钥将无法解密。若不慎更换，请由管理员在后台重新填写供应商密钥。

## 环境变量

复制 `.env.example` 为 `.env`，再填写生产值。`.env` 已被 `.gitignore` 和 `.dockerignore` 排除，禁止提交。

| 变量 | 说明 |
|---|---|
| `APP_ENV` | 生产环境设为 `production`（关闭接口文档、启用 Secure Cookie） |
| `APP_SECRET_KEY` | 长随机串，用于派生供应商密钥加密主密钥 |
| `DATA_DIR` | SQLite、上传文件与结果文件持久化目录，默认 `/data` |
| `COOKIE_SECURE` | HTTPS 生产环境设为 `true` |
| `SESSION_TTL_HOURS` | 会话有效期，默认 168 小时 |
| `MAX_UPLOAD_MB` | 容器允许的最大单文件 MB，默认 205 |
| `BOOTSTRAP_ADMIN_EMAIL` | 首次启动创建的管理员邮箱 |
| `BOOTSTRAP_ADMIN_PASSWORD` | 首次启动创建的管理员临时密码，登录后请修改 |
| `MINERU_API_TOKEN` | MinerU 精准解析 Token（仅服务器环境，首次启动加密入库） |
| `PADDLEOCR_ACCESS_TOKEN` | PaddleOCR Access Token（仅服务器环境，首次启动加密入库） |
| `PUBLIC_BASE_URL` | 公网访问地址，例如 `https://document.20030713.xyz` |
| `JOB_RUNNER_ENABLED` | 是否启动后台任务轮询，生产设为 `true` |

管理员首次启动后可以在后台修改供应商密钥，数据库中的新值优先并会持续保留。

## 本地开发

```bash
# 1. 后端
python -m venv .venv
.venv/Scripts/activate          # Windows
# source .venv/bin/activate     # Linux / macOS
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
uvicorn app.main:app --reload --port 8000

# 2. 前端（另一个终端）
cd frontend
npm install
npm run dev
```

前端开发服务器默认运行在 `http://localhost:5173`，并将 `/api` 代理到 `http://127.0.0.1:8000`。

## Docker 运行

```bash
cp .env.example .env
# 编辑 .env，填入随机密钥和管理员初始化信息
cp docker-compose.example.yml docker-compose.yml
docker compose up -d --build
```

容器只映射 `127.0.0.1:3100:8000`，由宿主机 OpenResty 或 1Panel 网站反向代理对外提供 HTTPS。持久化数据保存在命名卷 `docflow-data` 的 `/data` 中。

## 供应商接口说明

- **MinerU 精准解析**：上传文件先申请签名 URL（`/api/v4/file-urls/batch`）后 PUT 上传；URL 模式调用 `/api/v4/extract/task`；完成后下载 ZIP 并安全解压、重写图片地址。
- **MinerU Agent 轻量解析**：`/api/v1/agent/parse/file` 或 `/api/v1/agent/parse/url`，完成后下载 Markdown。
- **PaddleOCR**：文件以 multipart 提交、URL 以 JSON 提交到 `/api/v2/ocr/jobs`；轮询任务到 `done` 后下载 JSON，提取 `layoutParsingResults` 或 `ocrResults`，缓存可视化图片并归一化。 PaddleOCR 官方任务接口不返回 Word；勾选“生成 Word 文档”后由本站将归一化 Markdown 转成 DOCX。
- **额度查询**：MinerU 通过官方 `/api/v4/extract/status` 读取每日及累计页数；其中每天 1,000 页是最高优先级解析额度，超出后仍可继续解析但优先级降低，并非每日只能处理 1,000 页。PaddleOCR 官方任务 API 未开放额度接口，后台默认按管理员确认的 20,000 页/天手动额度展示，并用本站今日已完成页数估算使用比例与剩余；该额度可在供应商设置中修改，估算不包含官网或其他工具的消耗。
- 供应商凭据仅由后端在任务执行时解密使用，不会发送给浏览器或写入任务日志。
