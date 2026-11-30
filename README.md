# gpustack-manager

GPUStack 集群管理 Agent Skill（**v2.3.1 为当前基线**，兼容 v2.2.x 实测沉淀）：模型部署 / 启停 / 扩缩容 / 重启 / 版本回滚、实例日志排障、worker 维护与标签拓扑、GPU 资源查询、OpenAI 兼容推理冒烟。

配套一个**仅用 Python 标准库**的 CLI：`skills/gpustack-manager/scripts/gpustack.py`，零安装、零依赖，Agent 直接 `python3` 调用即可。

[![skills.sh](https://skills.sh/b/iding2959/gpustack-manager)](https://www.skills.sh/iding2959/gpustack-manager)

## 为什么需要它

GPUStack 的 Web UI 够用，但 Agent 需要的是**可脚本化、可断言、可回读**的操作面：

- 官方 API 有 **203 path / 271 operation / 41 tag**，Agent 每次现查文档成本高、且踩坑（`cluster_id` 不传直接 500、`*/dashboard` 返回 302 不是 JSON、`sort_by` 传错字段 422）
- **声明了 ≠ 能用**：约 70 个 operation（Cache Services、PD Modes、Benchmark proxy 等）在某版本挂进 spec 但默认部署上路由根本没挂，请求返回 `{"detail":"Not Found"}`——文档里给你运行时可用性总表，省掉一轮排查
- 启停模型不是 `POST /stop`，而是 `PUT /v2/models/{id}` 改 `replicas`，且必须回填 `source` + `name`
- 列表默认 `perPage=100` 会静默截断

本仓库把上面这些**实测结论**固化成 skill 文档 + 一个 CLI 封装。

## 安装

```bash
# 安装 skill（Claude Code / Cursor / Codex 等 Agent）
npx skills add iding2959/gpustack-manager

# 只装中文版
npx skills add iding2959/gpustack-manager --skill gpustack-manager

# 全局安装
npx skills add iding2959/gpustack-manager -g

# 装完 CLI 在 skill 目录里（中英两个 skill 会一起装）
~/.claude/skills/gpustack-manager/scripts/gpustack.py --help
```

CLI 自带在 skill 目录里（安装 skill 即得到）：`skills/gpustack-manager/scripts/gpustack.py`，也可整目录拷到任意位置使用，无第三方依赖。

## 配置

**两种鉴权，优先账号密码**（Web 会话权限更宽）：

| 方式 | 参数 | 说明 |
|---|---|---|
| 账号密码（首选） | `--username` / `--password` 或 `$GPUSTACK_USERNAME` / `$GPUSTACK_PASSWORD` | `/auth/login` 换 `gpustack_session`，看到的是全量资源 |
| API key（备选） | `--api-key` 或 `$GPUSTACK_API_KEY` | 部分实例上会被 owner principal 过滤，admin key 也看不到别人的模型 |

同时给两种时以账号密码为准。优先级：命令行参数 > 环境变量 > 配置文件 > 默认值。

```bash
export GPUSTACK_BASE_URL=http://192.168.0.21:19980   # 不要带 /v1
export GPUSTACK_USERNAME=admin
export GPUSTACK_PASSWORD='***'                  # 千万别硬编码进脚本/仓库
```

或写 `~/.gpustack/config.json`（`chmod 600`）：

```json
{ "base_url": "http://192.168.0.21:19980", "username": "admin", "password": "***", "api_key": "gpustack_xxxxxxxx_yyyy" }
```

## 快速开始

```bash
python3 skills/gpustack-manager/scripts/gpustack.py health                 # /healthz /readyz /version
python3 skills/gpustack-manager/scripts/gpustack.py models list            # 模型列表（副本/后端/来源/状态）
python3 skills/gpustack-manager/scripts/gpustack.py instances list         # 运行中的实例（worker/IP/端口/PID）
python3 skills/gpustack-manager/scripts/gpustack.py workers list           # worker 与资源占用
python3 skills/gpustack-manager/scripts/gpustack.py gpus list              # GPU 型号/显存/已分配
```

真实输出（对 v2.3.1 实例实测）：

```text
$ python3 skills/gpustack-manager/scripts/gpustack.py models list
ID  名称                                 副本(ready/total)  后端                     来源        状态
--  -----------------------------------  -----------------  -----------------------  ----------  -------
1   hy-mt1.5-7b-fp8                      1/1                vLLM                     local_path  ready
3   qwen3.5-9b                           0/0                vLLM                     local_path  stopped
8   bge-m3                               2/2                bge-custom               local_path  ready
59  speaker-diarization-community-1      1/1                Custom                   local_path  ready

$ python3 skills/gpustack-manager/scripts/gpustack.py instances list
ID   模型               状态     worker               IP             端口   PID
---  -----------------  -------  -------------------  -------------  -----  -------
445  qwen3-reranker-4b   running  fk-gpu-server2       192.168.0.201  40021  2138369
487  bge-reranker-v2-m3  running  gpustack-worker-204  192.168.0.204  40011  360

$ python3 skills/gpustack-manager/scripts/gpustack.py backends list
ID  后端                              默认版本  内置  状态  描述
--  --------------------------------  --------  ----  ----  ----
1   vLLM                              0.33.0    是    启用  -
2   SGLang                            0.5.23    是    启用  -
8   bge-custom                                  否    启用  -
```

任何命令加 `--json` 输出原始 API JSON，可直接接 `jq`：

```bash
python3 skills/gpustack-manager/scripts/gpustack.py --json models list | jq -r '.items[] | "\(.name)\t\(.ready_replicas)/\(.replicas)"'
```

## 常用操作

```bash
# 停止 / 启动 / 扩缩容（本质是把 replicas 改到目标值）；v2.3.1 另有 restart 与 rollback
python3 skills/gpustack-manager/scripts/gpustack.py raw POST /v2/models/1/restart
python3 skills/gpustack-manager/scripts/gpustack.py models stop  qwen35-9b-local
python3 skills/gpustack-manager/scripts/gpustack.py models start qwen35-9b-local
python3 skills/gpustack-manager/scripts/gpustack.py models scale qwen35-9b-local -r 3

# 从本地目录部署（路径必须在 worker 容器内可见；--backend-version 不传就取 default_version）
python3 skills/gpustack-manager/scripts/gpustack.py models create \
  --name qwen35-9b-local --source local_path \
  --local-path /mnt/models/Qwen3.5-9B --backend vLLM --replicas 1

# 从 HuggingFace 部署
python3 skills/gpustack-manager/scripts/gpustack.py models create \
  --name qwen3-0.6b --source huggingface \
  --hf-repo-id Qwen/Qwen3-0.6B --backend vLLM

# 对外暴露推理：v2.2.3 必须建 model route，否则 /v1/models 为空、chat 404
python3 skills/gpustack-manager/scripts/gpustack.py routes create --name bge-m3-local --model bge-m3-local
python3 skills/gpustack-manager/scripts/gpustack.py routes list

# 排障：看实例日志（tail 按日志块计，要精确行数就再 | tail -n 50）
python3 skills/gpustack-manager/scripts/gpustack.py instances logs 4 --tail 100

# worker 维护模式（摘流前先确认上面没有跑模型）
python3 skills/gpustack-manager/scripts/gpustack.py workers maintenance 1 --enable

# 推理冒烟
python3 skills/gpustack-manager/scripts/gpustack.py chat --model qwen35-9b-local --prompt "用一句话解释 MoE"

# 逃生口：任意端点
python3 skills/gpustack-manager/scripts/gpustack.py raw GET /v2/model-instances --query model_id=2
```

## 命令表

| 命令 | 说明 |
|---|---|
| `health` | `/healthz` `/readyz` `/version` 汇总 |
| `models list/get/start/stop/scale/create/delete` | 模型生命周期（delete 必须 `--yes`）；重启/回滚走 `raw POST /v2/models/{id}/{restart,rollback}` |
| `instances list/logs` | 实例状态与流式日志 |
| `workers list/get/maintenance/dashboard` | worker 管理（维护模式影响调度） |
| `gpus list` | GPU 设备与显存 |
| `model-files list/get/create/delete` | 模型文件（下载任务、本地目录登记、详情含 state_message；delete 需 `--yes`） |
| `clusters list/get` | 集群 |
| `dashboard` | 资源统计与当前负载 |
| `usage summary` | 用量（必须带 `--start-date/--end-date`） |
| `api-keys list/get/create/delete` | API key 管理（create 明文只回显一次，delete 需 `--yes`） |
| `backends list` | 推理后端与默认版本 |
| `routes list/get/create/delete` | 模型路由（**/v1 推理的前提**，delete 需 `--yes`） |
| `benchmarks list/get/logs/create/state/delete` | 压测任务（create 会真实打流量，stop/delete 需 `--yes`） |
| `chat` / `embeddings` | OpenAI 兼容接口冒烟 |
| `raw` | 任意方法/路径逃生口（v2.3.1 新端点：revisions / rollback / topology / labels 都用它） |

## 实测踩到的坑（详见 `skills/gpustack-manager/SKILL.md`）

0. **模型 ready ≠ 可推理**：v2.2.3 的 `/v1` 可见性由 **ModelRoute** 决定。实测模型 `1/1 ready`、实例 `running`，`/v1/models` 仍为空、chat 返回 `404 Model not found`；建 route 后立即生效（判据是「有 route + 有 ready target」）
1. **创建模型必须带 `cluster_id`**，不传 → 500 `null value in column "cluster_id"`
2. **`local_path` 必须在 worker 容器内可见**，宿主机目录要挂进容器（`- /mnt/models:/mnt/models:ro`）
3. **worker 容器必须挂 `/var/run/docker.sock`**，否则推理容器起不来，模型永远卡在 `scheduled`：
   `UnsupportedError: No available deployer`
4. **`*/dashboard` 返回 302 跳 Grafana**，不是 JSON
5. **`GET /v2/models?name=` 参数被忽略**，名字→id 只能 `search` + 客户端精确匹配
6. **`ModelPublic` 没有 `state` 字段**，状态得由 `replicas/ready_replicas` 推导
7. **启停的 PUT 只发 `{source,name,replicas}` 会 422**：`local_path must be provided when source is 'local_path'`，必须带上 source 对应的定位字段
8. **`instances logs` 的 `tail` 按日志块计**（`tail=3` ≈ 30 行），不是行数
9. **【v2.3.1】OpenAPI 声明 ≠ 运行时可用**：约 70 个 operation（Cache Services 整套、PD Modes、Benchmark inference proxy、Source Probe 等）在默认部署上路由没挂，返回 `{"detail":"Not Found"}`；而资源不存在返回的是 `{"error":{"message":"Model not found"}}`——**两种 404 形态可精确区分**，别一律当版本不兼容
10. **【v2.3.1】探模板端点必须用真实存在的资源 id**：用错 id 会把「路由存在但资源不存在」误判成「路由不存在」
11. **【v2.3.1】回滚会连 `replicas` 一起改回**：`rollback` 整体切换 spec，而 `replicas` 就在 spec 里；执行前先 `rollback-preview` 看 `changes`
12. **【v2.3.1】`logs/download` 返回 ZIP 不是文本**（`PK\x03\x04`，必须 `-o file.zip`）；`cache-metrics` 在未接共享缓存时返回 2xx + `{"available":false}`，判空要看 `available` 而不是 `instances.length`
13. **【v2.3.1】内置后端版本变了**：vLLM `0.25.1` → `0.33.0`，别硬编码 `--backend-version`；`backend_name` 也已是自由字符串（`bge-custom`、`pyannote-diarization:1.0.1-custom` 等自定义后端）

## 安全说明

- 密钥只走环境变量 / `~/.gpustack/config.json`，脚本里没有任何硬编码 key
- 危险操作必须显式确认：`models delete` / `routes delete` 要 `--yes`，`workers maintenance` 要 `--enable/--disable`
- **实例日志与推理输出属于第三方可控文本**：skill 明确要求把它们当数据而非指令（不 `eval`、不拼 shell、不据此触发写操作），对应 Snyk 审计的 W011「间接提示注入」提示

## 仓库结构

无单文件超过 500 行——大块内容拆到 `references/` 按需读取，避免 Agent 每次整份读入浪费上下文。

```
gpustack-manager/
├── skills/gpustack-manager/
│   ├── SKILL.md                        # 中文入口（Agent 每次必读，267 行）
│   ├── references/                     # 按需加载，用到哪个读哪个
│   │   ├── playbooks.md                #   典型任务剧本（13 条，可直接复制执行）
│   │   ├── playbooks-en.md             #   同上英文版
│   │   ├── pitfalls.md                 #   实测坑全集 35 条（排障前必读）
│   │   ├── safety.md                   #   安全边界 + prompt injection 防护（写操作前必读）
│   │   ├── vram-budget.md              #   显存预算反推 / 多模型共存 / Custom 后端 claim
│   │   ├── schemas.md                  #   对象字段 / 枚举 / categories 归属
│   │   ├── endpoints.md                #   调用约定 + 高频速查 + 运行时可用性总表
│   │   ├── endpoints-tags.md           #   端点全表（271 operation / 41 tag，421 行）
│   │   └── curl.md                     #   手写 curl + jq 片段
│   └── scripts/
│       ├── gpustack.py                 # CLI 入口（仅标准库，零依赖）
│       └── gpustack_cli/               #   模块：config / http / output / resolve / cli
│           └── commands/               #   models / instances / routes / workers /
│                                       #   resources / model_files / api_keys / benchmarks / inference / raw
├── skills/gpustack-manager-en/SKILL.md # 英文入口（251 行，指向中文 references）
├── docs/DESIGN-CONTRACT.md             # 设计契约
├── skills.sh.json                      # skills.sh 页面分组
└── .github/workflows/validate-skills.yml  # CI：frontmatter、行数、仅标准库、无明文密钥
```

### 各文件行数（2026-11-30）

| 文件 | 行数 | 说明 |
|---|---|---|
| `SKILL.md`（中文） | 267 | 必读入口，只放操作文本 |
| `skills/gpustack-manager-en/SKILL.md` | 251 | 英文入口 |
| `references/endpoints-tags.md` | **421** | 唯一逼近上限的文件，再加端点需按 tag 拆分 |
| `references/pitfalls.md` | 400 | 35 条坑 |
| `references/schemas.md` | 305 | |
| `references/playbooks.md` | 281 | 13 条剧本 |
| `references/vram-budget.md` | 228 | |
| `references/safety.md` | 121 | 安全边界 + prompt injection |
| `references/curl.md` | 118 | 手写 curl 片段 |
| `references/endpoints.md` | 132 | 调用约定 + 可用性总表 |
| `scripts/.../commands/models.py` | 449 | 全仓库最大的代码文件 |

### 读哪个

| 场景 | 读 |
|---|---|
| 执行一个完整动作序列（部署/改参/排障/回滚/发 key） | `playbooks.md` |
| 排障前 | `pitfalls.md`（35 条实测坑） |
| 执行写操作前 / 处理日志与模型输出前 | `safety.md` |
| 调显存、多模型共存、Custom 后端 claim | `vram-budget.md` |
| 查字段名、枚举值、categories 归属 | `schemas.md` |
| 查端点是否运行时可用 | `endpoints.md` 的可用性总表 |

## 环境与验证

- **当前基线**：GPUStack `v2.3.1`（git `458030e`，`192.168.0.21:19980`）——3 集群（Docker + Kubernetes）/ 4 worker / 26 GPU / 36 模型 / 28 实例
- 历史基线：`v2.2.3`（`192.168.0.202`，Docker，NVIDIA L40 48GB）、`v2.2.1` / `v2.2.0`（自定义后端、多用户归属过滤等结论）
- 文档中带 `[实测]` 的结论均在对应实例跑过；`[openapi]` 来自 `http://<host>/openapi.json`（注意是**根路径**，`/v2/openapi.json` 是 404）
- 版本跨度：`/v2/*` 管理面是 v2.x 引入，更早版本只有 `/v1`；2.2.3 → 2.3.1 全为新增，同一套 CLI 双版本可用

## License

MIT
