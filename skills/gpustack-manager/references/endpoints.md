# GPUStack v2.3.1 端点地图（endpoints）

**何时读这个文件**：要确认某个能力的 HTTP 方法/路径/查询参数，或判断某个接口属于哪个 tag、在**运行时到底存不存在**时。

覆盖 **v2.3.1 全量 OpenAPI：203 path / 271 operation / 41 个 tag**（基线实例 `192.168.0.21:19980`）。
来源标注：`[openapi]` = 从 `/openapi.json`（OpenAPI 3.1.0，`info.version = v2.3.1`，git `458030e`）解析；`[实测]` = 对该实例发真实请求验证过。

> **本版最重要的认知**：OpenAPI 声明的 path **不等于运行时存在**。v2.3.1 的 spec 里有 70+ 个 operation 在默认部署上路由根本没有挂载（Cache Services、PD Modes、Benchmark proxy 等），请求返回 `{"detail":"Not Found"}`。本文档每个 tag 都标注了**运行时状态**，见 §3。

配套文件：`schemas.md`（字段含义）、`pitfalls.md`（踩坑）、`curl.md`（可直接跑的片段）。

## 1. 概览

### 1.1 基本信息

| 项 | 值 | 来源 |
|---|---|---|
| 产品 / 版本 | GPUStack `v2.3.1`（`/version` → `git_commit: 458030e`） | `[openapi]` `[实测]` |
| OpenAPI 位置 | **`GET /openapi.json`**（根路径；`/v2/openapi.json` 是 404） | `[实测]` |
| OpenAPI 版本 | 3.1.0，`servers` 为空（无 base 前缀，路径即 `/v2/...`） | `[openapi]` |
| 规模 | **203 path / 271 operation / 41 个 tag**（另有 2 个 operation 无 tag） | `[openapi]` |
| 对比 v2.2.3 | 133 / 190 / 33 —— 增量主要在 Cache Services、PD Modes、Benchmark proxy、Topology、Revisions | `[openapi]` |
| 管理面 | `/v2/*`（JSON，主流程分页包裹） | `[openapi]` |
| 推理面 | `/v1/*`（OpenAI 兼容，**15 个 operation**，比 2.2.3 多 `videos/sync`、`systemone`）、`/v1-openai/*`（旧别名 9 个）、`/v1/rerank` | `[openapi]` |
| 探针 | `/healthz` `/readyz` `/version`（无需鉴权；前两者返回 JSON 字符串 `"ok"`） | `[openapi]` `[实测]` |

**base URL 不要带 `/v1`**：`--base-url http://host:port` 即可，路径里已含版本段。

### 1.2 鉴权

OpenAPI 声明 4 种 security scheme，所有 `/v2/*`、`/v1/*`（除探针与登录类）同时接受 `[openapi]`：

| scheme | 形式 | 实测 |
|---|---|---|
| `HTTPBearer` | `Authorization: Bearer <key>` | 200 ✅（最常用） |
| `APIKeyHeader` | `X-API-Key: <key>` | 200 ✅ |
| `HTTPBasic` | `Authorization: Basic base64(user:pass)` | 401 ❌（要用 API key 语义，不是 Web 密码） |
| `APIKeyCookie` | Cookie `gpustack_session`（Web 登录态） | 由 `POST /auth/login` 换取，CLI 已内置 |

- 无 key / 错 key → `401 {"code":401,"reason":"Unauthorized","message":"Invalid authentication credentials"}` `[实测]`
- `/healthz` `/readyz` `/version` `/auth/config` 无需鉴权
- v2.3.1 的 `/v2/benchmark-proxy/*`、`/v2/model-providers/*` 还声明了可选 header `x-organization-id`（多租户用，单租户实例忽略）`[openapi]`

### 1.3 分页约定

绝大多数 `/v2/*` 分页列表端点共用：`page`（默认 **1**）、`perPage`（默认 **100**）、`watch`（默认 false）、`sort_by`。

```json
{"items": [ ... ], "pagination": {"page":1, "perPage":100, "total":123, "totalPage":2}}
```

- 包裹 schema 形如 `PaginatedList_ModelPublic_`：`items` + `pagination`，只有 `pagination` 是 required `[openapi]`
- **默认只回 100 条**：`GET /v2/model-sets` 返回 `total:123, totalPage:2`，必须翻页 `[实测]`
- **例外：`/v2/models/{id}/revisions` 的 `perPage` 默认是 20**（实测 `perPage:20`），不是 100 `[实测]`
- `perPage` 服务端不设上限（`perPage=100000` 照收）`[实测]`；但 **`perPage=0` 直接 500**（`division by zero`）`[实测]`
- `page=0` 不报错，等同第 1 页 `[实测]`
- `watch=true` 是长轮询（服务端 hold 住连接直到有变更），CLI 不要默认开 `[openapi]` `[实测]`（3 秒无响应）
- `sort_by`：**字段是每个端点各自的白名单**，白名单外的字段（如到处都在用的 `-id`）会 422 并回一份允许列表 `[实测]`

| 端点 | 允许的 sort_by 字段 `[实测]` |
|---|---|
| `/v2/models` | `name, source, cluster_id, replicas, ready_replicas, created_at, updated_at` |
| `/v2/workers` | `name, state, ip, status.cpu.utilization_rate, status.memory.utilization_rate, gpus, created_at, updated_at` |
| `/v2/gpu-devices` | `name, index, cluster_id, worker_name, vendor, temperature, core.utilization_rate, memory.utilization_rate, created_at, updated_at` |
| `/v2/api-keys` | `name, expires_at, created_at, updated_at` |
| `/v2/clusters` | `name, provider, state, workers, ready_workers, gpus, models, created_at, updated_at` |
| `/v2/model-files` | `source, worker_id, state, resolved_paths, created_at, updated_at` |
| `/v2/users` | `username, is_admin, full_name, source, is_active, created_at, updated_at` |
| `/v2/benchmarks` | 名字/数据集/模型/state、各性能指标、`created_at, updated_at` |
| `/v2/model-instances` `/v2/model-routes` `/v2/model-sets` `/v2/model-providers` `/v2/model-route-targets` | 不校验（传 `-id` 不报错，但是否真排序未验证——model-sets 实测无效果） |

### 1.4 响应包裹形态

| 场景 | 形态 | 来源 |
|---|---|---|
| 列表（主流） | `{"items":[...], "pagination":{...}}` | `[openapi]` `[实测]` |
| 列表（**无分页包裹**） | 只有 `{"items":[...]}`：`/v2/gpu-instance-types`、`/v2/inference-backends/list`、`/v2/dashboard/usage` | `[openapi]` `[实测]` |
| 单对象（GET/POST/PUT） | **裸对象**，无 `data`/`item` 包裹 | `[openapi]` `[实测]` |
| `/v2/models/{id}/instances` | `{items, pagination}`（不是裸数组） | `[实测]` |
| `/v2/inference-backends/all` | **裸数组** `[...]` | `[实测]` |
| `/healthz` `/readyz` | `application/json`，body 是 JSON 字符串 `"ok"`（不是对象） | `[实测]` |
| `/v2/model-instances/{id}/logs` | `text/plain; charset=utf-8` 流式文本，**不是 JSON** | `[实测]` |
| `/v2/model-instances/{id}/logs/download` | **ZIP 二进制**（`PK\x03\x04` 开头，内含 `<worker>.Preparation.log` 等），必须 `-o` 存盘 | `[实测]` |
| `*/dashboard`（worker / model / model-instance / cluster） | **HTTP 302**，`Location` 指向 Grafana；不加 `-i`/`-L` 会直接拿到 `<html>` | `[实测]` |
| `/v1/models` | OpenAI 形态 `{"object":"list","data":[]}` | `[openapi]` `[实测]` |

### 1.5 错误格式

统一 `ErrorResponse`：`{code:int, reason:str, message:str}` `[openapi]`。

| HTTP | 示例 `message` | 来源 |
|---|---|---|
| 400 | `Bad Request` | `[openapi]` |
| 401 | `Invalid authentication credentials` | `[实测]` |
| 403 | `Forbidden`（如 management key 打 `/v1`） | `[openapi]` |
| 404 | **两种形态要分清**：`{"detail":"Not Found"}` = **路由不存在**（OpenAPI 声明了但运行时没挂）；`{"error":{"message":"Model not found",...}}` = **路由存在、资源不存在** | `[实测]` |
| 405 | `{"detail":"Method Not Allowed"}` = 方法错（如对 `POST /v1/score` 发 GET） | `[实测]` |
| 409 | `Conflict`（同名资源） | `[openapi]` |
| 422 | `1 validation errors:\n {'type': 'missing', 'loc': ('query', 'start_date'), ...}` | `[实测]` |
| 500 | `Unexpected error occurred: division by zero` | `[实测]` |
| 503 | `Service Unavailable` | `[openapi]` |

422 的 `message` 是 **Pydantic 原文多行字符串**（含 `loc`/`msg`/`ctx`），打印时保留换行更易读 `[实测]`。

## 2. 端点全表（按 tag）

**v2.3.1 全部 271 个 operation 的逐条表格在 [`endpoints-tags.md`](endpoints-tags.md)**（按 43 个 tag 分组，含运行时可用性标记）。

主文件只保留这一层导航，避免一次性读入 500+ 行：

| 分区 | 文件 / 章节 | 内容 |
|---|---|---|
| 概览、鉴权、分页、包裹形态、错误格式 | 本文件 §1 | 调用约定 |
| 各 tag 端点全表 | `endpoints-tags.md` | 43 组 / 271 个 operation 逐条 |
| **运行时可用性总表** | 本文件 §3 | 哪些 tag 在默认部署上整个 404 |
| 字段定义 | `schemas.md` | 对象字段 / 枚举 |
| 排障 | `pitfalls.md` | 踩坑全集 |

日常高频端点速查（够用就不用翻全表）：

| 用途 | 方法与路径 |
|---|---|
| 探针 / 当前用户 | `GET /healthz` `/readyz` `/version` `/v2/users/me` |
| 集群 / worker / GPU | `GET /v2/clusters[/{id}]` `GET /v2/workers[/{id}]` `GET /v2/gpu-devices` |
| 模型 | `GET/POST /v2/models` `GET/PUT/DELETE /v2/models/{id}` |
| 模型版本 / 回滚（2.3.1） | `GET /v2/models/{id}/revisions[/{revision}]` `POST /v2/models/{id}/rollback` |
| 模型实例 | `GET /v2/model-instances[/{id}]` `GET /v2/model-instances/{id}/logs` `GET /v2/models/{id}/instances` |
| 路由 / 后端 / 模型文件 | `GET/POST /v2/model-routes` `GET /v2/inference-backends` `GET /v2/model-files` |
| 后端与版本 | `GET/POST /v2/inference-backends` `GET/PUT/DELETE /v2/inference-backends/{id}`（PUT 必须带 `backend_name` + 全量 `version_configs`） |
| runner 目录 | `GET /v2/runner-override-entries?perPage=500`（生效目录）`GET/PUT /v2/ota-sources/built-in-backend`（**custom 只收 `source_type=url`**）`POST /v2/ota-sources/built-in-backend/reload` |
| 概览 / 用量 | `GET /v2/dashboard` `GET /v2/usage/summary?start_date=&end_date=` `GET /v2/usage/meta` |
| 拓扑 / worker 标签（2.3.1） | `GET /v2/clusters/{id}/topology` `GET /v2/workers/label-options` |
| OpenAI 兼容 | `POST /v1/chat/completions` `POST /v1/embeddings` `GET /v1/models` |

