# GPUStack 踩坑清单（pitfalls）

**何时读这个文件**：调 API 出现 422/500/404、启停模型不生效、`/v1` 调不通、分页漏数据、日志行数对不上时，先读这里再改代码。
共 **35 条**（§5.1–§5.35），每条都标了 `[openapi]`（从 OpenAPI/schema 推出）或 `[实测]`（对真实实例发的请求验证）。
版本覆盖：v2.2.0 / v2.2.3 / **v2.3.1**（v2.3.1 相关条目以「2.3.1」标注，基线实例 `192.168.0.21:19980`）。
配套文件：`endpoints.md`（路径与参数）、`schemas.md`（字段含义）、`curl.md`（可直接跑的片段）。

## 5. 坑与注意

### 5.1 启停模型 = PUT 改 `replicas`，且必须回填 `source` + `name`

- 停止：`PUT /v2/models/{id}` body `{"name":..., "source":..., "replicas":0}` → 实例被回收、`ready_replicas` 归 0
- 启动/扩缩：同一端点 `replicas: N`
- **`ModelUpdate` 的 `required` 是 `source` + `name`**（`[openapi]` 的 required 列表），只发 `{"replicas":0}` 会 **422**；而只发 `name`+`source`+`replicas` **同样会 422**——还差该 source 的定位字段（`local_path` / `huggingface_repo_id` / `model_scope_model_id`），见 §5.20 `[实测]`
- 实例 id 会重建：旧实例被回收、新实例拿新 id（实测 2 → 3），查询实例要用 `model_id` 过滤而不是记旧 id `[实测]`

### 5.2 不要回写 GET 回来的整个对象

把 `GET /v2/models/{id}` 的结果原样 PUT 回去，会带上 `id/created_at/updated_at/ready_replicas/owner_principal_id/access_policy` 等只读或非预期字段，属于旧脚本的隐患 `[openapi]` `[实测]`。

**正确做法：只提交 `name` + `source` + 该 source 的定位字段 + 新的 `replicas`（见 §5.20）。**

### 5.3 `POST /v2/models` 必须显式带 `cluster_id`

schema 里 `cluster_id` 是可选，但不传直接 **500**（`null value in column "cluster_id" violates not-null constraint`）`[实测]`。CLI 应从 `GET /v2/clusters` 里取 `is_default=true` 的集群（实测 `id=1, name="Default Cluster"`）。

### 5.4 `backend` 传显示名，不传小写 id

`GET /v2/inference-backends` 实测返回 4 个：`vLLM`、`SGLang`、`MindIE`、`VoxBox`；`default_version` 为 `"0.25.1"`。模型创建时 `backend` 字段填这些**显示名**，填 `vllm` 后端会不匹配 `[实测]`。另有 `GET /v2/inference-backends/backend_name/{backend_name}` 按名取详情 `[openapi]`。

### 5.5 `GET /v2/workers` 没有 tag

`GET /v2/workers`、`POST /v2/workers`、`GET /v2/workers/{id}` 以及 `GET /v2/clusters/{id}/manifests` 在 OpenAPI 里 `tags` 为空（`[openapi]`）。按 tag 自动生成客户端/文档会漏掉这些，必须单独补。

### 5.6 `/v1/models` ≠ `/v2/models`

- `/v2/models` 是管理视图：全部模型、含未就绪/已停止的、返回完整对象 `[实测]`
- `/v1/models` 是 OpenAI 兼容视图：`{"object":"list","data":[...]}`，内容来自 **ModelRoute**（不是 Model 表），且要求 target 就绪。实测 `/v2/models` 有 1 个模型而 `/v1/models` 返回 `data: []`，建路由后才出现 `[实测]`
- 决定因素是路由而非 `access_policy`——详见 §5.19
- 做「模型是否可推理」判断时，两个都要看：v2 管理状态 + 路由/target 状态

### 5.7 `model-instances` 是派生资源

实例由模型 `replicas` 派生，**停模型不要直接 `DELETE /v2/model-instances/{id}`**：删了调度器会按 `replicas` 重建，而且实例 id 会变 `[实测]`（`replicas` 才是唯一事实来源）。

### 5.8 分页默认 100，必须翻页

`perPage` 默认 **100**。实测 `GET /v2/model-sets` 返回 `total:123, totalPage:2`，只取第一页会静默丢 23 条 `[实测]`。遍历时循环到 `page > totalPage`。

### 5.9 `perPage=0` 会 500

`GET /v2/models?perPage=0` → `500 {"code":500,"reason":"Internal Server Error","message":"Unexpected error occurred: division by zero"}` `[实测]`。做参数校验时把 `perPage >= 1` 挡在客户端。

### 5.10 `sort_by` 白名单每端点不同，且不保证排序生效

通用 `sort_by=-id` 在 `/v2/models`、`/v2/workers`、`/v2/gpu-devices`、`/v2/api-keys`、`/v2/clusters`、`/v2/users`、`/v2/model-files`、`/v2/benchmarks` 上都会 **422**（`Field 'id' is not sortable. Allowed fields: ...`）`[实测]`。

反过来，没有白名单校验的端点（如 `/v2/model-sets`）**不报错但也不排序**（`name`、`-name`、不传三者顺序一致）`[实测]`。结论：要保证顺序就自己排序，别指望服务端 `sort_by`。

### 5.11 `/v2/models` 没有 `name` 过滤参数

`GET /v2/models?name=zzz` 会**原样返回全部模型**（参数被忽略，不报错）`[实测]`。按名字解析 id 必须走 `?search=` 再客户端精确匹配，或先 `GET /v2/models?search=<name>` 后比对 `name`。

### 5.12 `*/dashboard` 是 302，不是 JSON

| 端点 | 实测结果 |
|---|---|
| `GET /v2/workers/{id}/dashboard` | `302 → /grafana/d/gpustack-worker/...` |
| `GET /v2/models/{id}/dashboard` | `302 → /grafana/d/gpustack-model/...` |
| `GET /v2/model-instances/{id}/dashboard` | `302 → /grafana/d/gpustack-model/...&var-model_instance_name=...` |
| `GET /v2/clusters/{id}/dashboard` | `302 → /grafana/d/gpustack-worker/...` |

OpenAPI 里这些端点的 `responses.200` 声明的是 JSON，**与实际不符** `[openapi]` `[实测]`。CLI 必须单独处理：不要 `-L` 跟着跳到 Grafana HTML，而是打印 `Location` 让用户浏览器打开。

### 5.13 `usage summary` 必填日期

`GET /v2/usage/summary` 缺 `start_date`/`end_date` → `422`，`message` 是 Pydantic 双错列表 `[实测]`。格式 `YYYY-MM-DD`。

### 5.14 实例日志是纯文本流

`GET /v2/model-instances/{id}/logs` 返回 `text/plain; charset=utf-8`。`follow=true` 时是 chunked 长连接，别用一次性 `json.loads` 去解析 `[实测]`。日志源要先看 `/log-options`（worker + 重启轮次 + 容器名）。

`tail` 的语义**不是行数**：实测 `tail=3` 返回约 30 行、`tail=200` 接近全量——它按「日志块」切分，多行块整体返回 `[实测]`。要精确行数只能客户端再截：`gpustack.py instances logs <id> | tail -n 20`。

### 5.15 `local_path` 必须在 worker 容器内可见

`source=local_path` 时路径是**worker 容器里的路径**，宿主机 `/mnt/models` 需要 `- /mnt/models:/mnt/models:ro` 挂进容器，否则模型会卡在 `scheduled`/`downloading` `[实测]`。

### 5.16 版本差异：`/v2/*` 是 v2.x 才有的管理面

- 本快照 v2.2.3 的管理面全部在 `/v2/*`，推理面在 `/v1/*`；更早的 GPUStack（v2.0 之前）只有 `/v1/*`——这条来自项目交接结论（`DESIGN-CONTRACT.md`），**本文未逐版本验证**（不在本文来源标注体系内）
- base URL **不要带 `/v1`**，也不要带 `/v2`，路径本身已含
- `/v1-openai/*` 是旧别名，新代码用 `/v1/*`
- 先用 `/version`（无需鉴权）拿版本，再决定走哪套路径

### 5.17 `state` 字段只存在于实例/worker，不在模型

见 `schemas.md` §3.1：`ModelPublic` 无 `state`。CLI 的 `models list --state` 是在**查询参数**上做服务端过滤（`ModelStateFilterEnum`），不能用返回字段再筛一次；表格里的「状态」列应由 `replicas/ready_replicas` 推导或联查实例 `[openapi]` `[实测]`。

### 5.18 列表响应有三种包裹形态，别一律当分页

| 形态 | 端点 | 处理方式 |
|---|---|---|
| `{items, pagination}` | 绝大多数 `/v2/*` 列表 | 按 `pagination.totalPage` 翻页 |
| `{items}`（**无 pagination**） | `/v2/gpu-instance-types`、`/v2/inference-backends/list`、`/v2/dashboard/usage` | 直接取 `items`，没有翻页能力 |
| 裸数组 `[...]` | `/v2/inference-backends/all` | 直接 `length` |

三种都实测过 `[openapi]` `[实测]`。写通用客户端时先判 `has("items")` 再判 `pagination` 是否存在，否则 `r["pagination"]["totalPage"]` 会 KeyError。

### 5.19 模型 `ready` ≠ `/v1` 可推理：`/v1` 可见性由 ModelRoute 决定

- 实测：模型 `qwen35-9b-local` 为 `replicas=1 / ready_replicas=1`、实例 `state=running`，但 `GET /v1/models` 返回 `{"data":[],"object":"list"}`，`POST /v1/chat/completions` 返回

  ```json
  {"error":{"message":"Model not found","code":404,"type":"NotFound"}}
  ```

  `[实测]`
- 执行 `POST /v2/model-routes {"name":"qwen35-9b-local","targets":[{"model_id":2,"weight":1}]}` 成功后，`/v1/models` **立刻**列出该模型，chat 成功 `[实测]`
- 结论：**`/v1` 的模型可见性由 ModelRoute（+ target 就绪状态）决定，不是 Model 本身**；`access_policy` 不参与这个判定——实测模型与路由都是 `authed`，行为只随「有没有路由 / target 是否就绪」变化，把模型 ready 了也不会自动出现在 `/v1` `[实测]`
- 反向验证：模型停掉（`replicas=0`）后路由仍在，但 `targets=1 / ready_targets=0`、target `state=unavailable`，`/v1/models` **重新变空** `[实测]` → 双重条件：**有路由 + 有 ready target**
- 排障顺序：`GET /v2/model-routes`（**空列表 = 没有任何模型对外暴露**）→ 看 `targets` vs `ready_targets` → `GET /v2/model-route-targets?route_id=N` 看每个 target 的 `state` → 最后才查模型/实例状态
- 另注意：`/v1/*` 的错误是 **OpenAI 格式** `{"error":{"message","code","type"}}`，与 `/v2/*` 的 `{code,reason,message}` 不同，客户端要分开解析 `[实测]`

### 5.20 `PUT /v2/models/{id}` 必须按 `source` 携带定位字段

只发 `{"source":"local_path","name":"...","replicas":0}` 会 422：

```json
{"code":422,"reason":"Invalid","message":"... local_path must be provided when source is 'local_path'"}
```

`[实测]`。Pydantic 的 required 只有 `source`+`name`，但服务端还有一层按 source 的交叉校验 `[openapi]` `[实测]`：

| `source` | 必须一起带的定位字段 | 可选 |
|---|---|---|
| `local_path` | `local_path` | — |
| `huggingface` | `huggingface_repo_id` | `huggingface_filename` |
| `model_scope` | `model_scope_model_id` | `model_scope_file_path` |

正确做法：从 `GET /v2/models/{id}` 里**只取** `name` + `source` + 对应定位字段 + 新的 `replicas`，其余字段（`id`/`created_at`/`ready_replicas`/`state`…）不要回写（见 §5.2）。`[实测]`

---

### 5.21 `/v2/models` 只返回「归属当前 principal」的行，admin 也不例外

v2.2.0 实测（实例只有 1 个用户 `admin`、所有 API key 的 `owner_principal_id` 都是 1）：

- 用该 key 新建一个 `replicas=0` 的模型 → **立刻出现在 `/v2/models`**（id=35，`owner_principal_id=1`），删掉即消失。
- 同一集群里另有 24 个模型（`dashboard?cluster_id=1` 的 `model_count`），`GET /v2/models/{id}` 扫 id 1..40 **除自己那条外全部 404**；`/v2/models` 无论加 `cluster_id`、`x-organization-id`（1..8）、`owner_principal_id`、`all=true` 都是 `total=0`。
- 这些模型在 `GET /v2/my-models` 里可见（26 条，`owner_principal_id=7`），`targets/ready_targets` 正常，`/v1` 调用正常。

结论：列表与详情都按 **owner principal 相等** 过滤，`is_admin=true` **不会**绕过；`owner_principal_id=7` 是另一类 principal（组织/system 级）持有的历史数据。加 org 头无效。`[实测]`

绕开方式（按推荐顺序）：

1. **改用账号密码登录**（首选）：`--username admin --password ...` → `POST /auth/login` 拿 `gpustack_session`，同一实例 `/v2/models` 立刻返回全部 24 条、`instances list` 23 条也全都在。CLI 已支持，且**同时给两种凭据时以账号密码为准**。
2. `dashboard --cluster-id <id>` + `my-models` + `model-files` 交叉看聚合与对外入口（只有 API key 时的替代视图）。
3. 拿 owner principal 对应凭据，或服务端查库（`select owner_principal_id, count(*) from models group by 1;`）。

### 5.22 `/v2/dashboard` 不带 `cluster_id` 可能全 0

该端点按「当前集群」统计，多集群实例上默认集群未必是有负载的那个（实测 3 集群实例上不带参数返回全 0，带 `cluster_id=1` 才拿到 3 worker / 20 GPU / 24 模型 / 23 实例）。CLI 提供 `dashboard --cluster-id N`。`[实测]`

### 5.23 2.2.x 之间管理面一致；2.3.x 是增量而非破坏

- **v2.2.0 vs v2.2.3**：131 vs 133 path，差异仅 `/auth/cas/login`、`/auth/cas/callback`；`/v2/models`、`/v2/dashboard` 查询参数完全相同 `[实测]`
- **v2.2.3 vs v2.3.1**：133 → **203** path、190 → **271** operation、33 → **41** tag，但**全部是新增**：`/v2/models`、`/v2/model-instances`、`/v2/clusters`、`/v2/model-routes` 等核心路径的方法与查询参数未变，`PUT /v2/models/{id}` 的启停语义、`cluster_id` 必填、定位字段交叉校验等既有约束全部沿用 `[实测]` `[openapi]`
- 实测同一套 CLI（29 子命令）对 v2.2.3 与 v2.3.1 双版本全部跑通，**未做任何代码改动** `[实测]`

**推论**：跨 2.2→2.3 的故障优先怀疑数据/权限/新端点未启用（§5.27），而不是"接口不兼容"。

### 5.24 自定义后端的镜像是「配置决定」，不是自动匹配

自定义后端（`backend_name` 自定）的镜像全部来自后端配置：`GET /v2/inference-backends/{id}` 的 `version_configs[version].image_name`，部署时 `--backend/--backend-version` 命中哪一项就用哪个镜像。`[openapi]` `[实测]`

失败路径：目标 worker 本地没有该镜像 → 尝试从默认 registry 拉取 → 拉不到则实例 `error`，且 `restart_on_error=true` 时会反复重试，`state_message` 为 `Failed to pull image <registry>/<image>`。排障顺序：① 看 `version_configs` 里这个版本到底指向哪个镜像；② 到目标 worker `docker images` 确认；③ 都对不上就用 `--image-name` 显式指定。`[实测]`

### 5.25 模型文件登记的唯一键与失败态

`POST /v2/model-files` 的 `(local_path, worker_id)` 是唯一键：同路径同 worker → `409 AlreadyExists`；同路径换 worker → 允许；目标 worker 上路径不存在 → `state=error`、`state_message="Path does not exist: /mnt/models/xxx"`；成功 → `state=ready` 且自动回填 `size`（成功后会回填 `size`，单位字节）。`[实测]`

### 5.26 指定卡部署的写法与核对

`gpu_selector={"gpu_ids":["gpu-worker-206:cuda:4"]}`（id 来自 `GET /v2/gpu-devices` 的 `id`）能精确钉卡：实测实例落到 `worker_name=gpu-worker-206`、`gpu_indexes=[4]`，跑完删除后该卡 `used` 立即回落到基线、无残留容器。只写 `gpus_per_replica` 则是“要一张卡”，具体哪张由调度决定。`[实测]`

### 5.27 【2.3.1】OpenAPI 声明 ≠ 运行时可用：两种 404 必须分清

v2.3.1 的 `/openapi.json` 有 271 个 operation，但默认 Docker 部署上**约 70 个端点路由根本没挂**。请求它们返回 `{"detail":"Not Found"}`。

判据（实测，非常关键）：

| 响应体 | 含义 |
|---|---|
| `{"detail":"Not Found"}` | **路由不存在** —— spec 里有、运行时没挂载（功能未启用/未开 license） |
| `{"error":{"message":"Model not found","code":404,"type":"NotFound"}}` | **路由存在，资源不存在** —— id 传错了 |
| `{"detail":"Method Not Allowed"}` | 路由存在，但方法错（如对 `POST /v1/score` 发 GET） |

默认部署上整块 404 的 tag：`Cache Services`(12) `Cache Service Instances`(3) `Cache Providers`(2) `PD Modes`(2) `Benchmark inference proxy`(15) `Source Probe`(2) `runner-override-entries`(1) `gpu-instance-types/aggregated`、`gpu-instance-type-flavors`(3)。完整表见 `endpoints.md` §3。`[实测]`

**推论**：写排障自动化时，见到 404 先看响应体形态再判因，别一律当"参数错"或"版本不兼容"。

### 5.28 【2.3.1】探模板端点必须用「真实存在的资源 id」

这是我上一轮误判的根因：`GET /v2/models/{id}/revisions` 第一次探到 404，是因为我用了不存在的 model id（`/v2/models/1` 恰好也存在，但 `/v2/models/445` 不存在——445 是**实例** id 不是模型 id）。换成真实 id 后立刻 200。`[实测]`

探针纪律：
1. 先 `GET /v2/models` 取一个真实 `id`，再拼 `/v2/models/<该id>/revisions`；
2. 实例类端点用 `GET /v2/model-instances` 的 `id`；
3. 别拿 worker_id、model_id、instance_id 互相混用。

### 5.29 【2.3.1】模型版本 / 回滚 / 重启三件套

v2.3.1 新增：

| 能力 | 端点 | 实测 |
|---|---|---|
| 版本历史 | `GET /v2/models/{id}/revisions` | `{items:[{id,model_id,revision,created_at,created_by}],pagination}`，**`perPage` 默认 20**（不是 100） |
| 单版本 | `GET /v2/models/{id}/revisions/{revision}` | 多一个 `spec`（当时的模型定义快照） |
| 删版本 | `DELETE /v2/models/{id}/revisions/{revision}` | — |
| 预演回滚 | `POST /v2/models/{id}/rollback-preview` | 需 body |
| 回滚 | `POST /v2/models/{id}/rollback` | 需 body |
| **重启** | `POST /v2/models/{id}/restart` | 比 stop+start 少一次状态机往返，**实例 id 会变** |

回滚前先 `rollback-preview` 看 spec 差异——回滚会把模型定义整体切回旧 revision，`replicas` 也在 `spec` 里，可能连带改变副本数。`[实测]`

### 5.30 【2.3.1】`logs/download` 返回 ZIP，`cache-metrics` 可能 unavailable

- `GET /v2/model-instances/{id}/logs/download` 返回 **ZIP 二进制**（`PK\x03\x04` 开头，内含 `<worker>.Preparation.log` 等多个文件）。**必须 `-o file.zip` 存盘**；直接看会是一堆乱码，`| jq` 必然失败。`[实测]`
- `GET /v2/models/{id}/cache-metrics` 在没接共享缓存时返回 `{"available":false,"reason":"The deployment does not use a shared cache service","window":null,"instances":[]}` —— **这是正常返回不是错误**，2xx 但 `available=false`。判空要判 `available` 字段而不是 `instances.length`。`[实测]`

### 5.31 【2.3.1】worker 标签与集群拓扑（新能力，默认值很朴素）

- `GET /v2/workers/{id}` 自 v2.3.1 起带 `labels` 字段，默认只有 `{"os":"linux","arch":"amd64","worker-name":"<name>"}` `[实测]`
- `GET /v2/workers/label-options` 返回集群内已有标签键与可选值：`[{key:"arch",values:[...]},{key:"os",...},{key:"worker-name",values:[全部worker名]}]`，用于给 `POST /v2/workers/labels` 挑取值 `[实测]`
- `GET /v2/clusters/{id}/topology` 返回拓扑**词表**（`vocabulary.fields` = Zone/Rack 等层级，`known_keys` = 现有标签键及其归属层级与说明），**不是拓扑实例数据**；实际填拓扑要 `POST /v2/clusters/{id}/topology/locations`（需 body）`[实测]`
- 常见 known_keys：`topology.gpustack.ai/accelerator-domain`（NVLink/HCCS/UB 域，需手工填）、`nvidia.com/gpu.clique`（GPU 驱动写入）、`network.topology.nvidia.com/accelerator`

### 5.32 【2.3.1】内置后端版本变了，`backend_name` 不再是四选一

| 后端 | v2.2.3 | v2.3.1 |
|---|---|---|
| vLLM | 0.25.1 | **0.33.0** |
| SGLang | — | 0.5.23 |
| MindIE | — | 2.3.0 |
| VoxBox | — | 0.0.21 |

**不要硬编码 `0.25.1`**：`--backend-version` 不传就取 `default_version`，跨版本部署脚本应显式查 `backends list` 再填。

同时 `backend_name` 已是自由字符串：实测实例上有 `bge-custom`、`visual-embedding-custom`、`pyannote-diarization:1.0.1-custom` 等自定义后端，`--backend` 直接传这些名字即可，不要再假设"只有 vLLM/SGLang/MindIE/VoxBox 四个"。`[实测]`

**但不要一有新镜像就建后端**：vLLM/SGLang 这类内置引擎的新镜像要加成**版本**（`backends add-version`），自定义后端只留给非内置引擎。判据与流程见 `playbooks.md` §4.10。

### 5.33 `PUT /v2/models/{id}` 改参数不重建实例（改完必须 stop+start）

改后端参数（`backend_parameters` / `env` / `image_name` / `gpu_selector`）后：

- `models get` / `GET /v2/models/{id}` **立刻显示新值**，但**运行中的实例仍跑旧参数**；
- 判据是实例日志开头的 `non-default args:` 一行——它反映的是真正传给 vLLM 的参数，不是数据库记录；
- 必须 `models stop` → `models start`，新实例（id 会变）才用新参数重建 `[实测]`。

实测踩过：把 `--gpu-memory-utilization` 从 0.75 改成 0.68，`models get` 显示 0.68，但日志里 util 仍是 0.75，
以为是参数没写进去，实际是实例没重建。只改 `replicas` 的 start/stop/scale 不受此影响（那条路径本来就会重建）。

写配置时容易连带踩的另一个坑：`--backend-parameter` 是**整体替换**而非追加，
所以改参前必须先 `models get` 看清现有全部 flag，否则一次 PUT 会把没列出的参数全部抹掉。


### 5.33b 共卡放不下：先调 util，别先改 claim

两个模型挤一张卡时实例反复 `starting`→重启，最常见原因不是显存不够，是**claim 之和超了卡总量**：
vLLM claim = `util × 卡总量`。实测 L4（23.99 GiB）上 turbo util 0.9（21.5）+ whisper util 0.3（7.2）= 28.7 GiB，起不来；
把 turbo 降到 0.45（11.6）、whisper 用 0.4（9.6）合计 20.39 GiB，一次通过。`[实测]`

顺序：

1. 先 `--gpu-memory-utilization`（vLLM/SGLang），改完 stop+start，claim 自动跟随；
2. 只有**后端没有显存参数**时才 `PUT /v2/model-instances/{id}` 改 `computed_resource_claim`：
   Custom 自建镜像、以及 `--omni` 扩散类模型（**传 util 也不改善 claim**，gpustack 只按模型文件大小估）。

### 5.34 排障必须先 `log-options`：分清「准备日志」和「引擎日志」，并能取历史轮次

看日志最容易犯的错：直接拉 `instances logs` 看到一大段就以为全了，实际上
**vLLM 的报错和启动参数在另一个容器里**，而且实例重建后旧轮次的日志会丢。

`GET /v2/model-instances/{id}/log-options` 会列出这台实例在 worker 上的**所有日志来源**：

```bash
curl -s -b $CK "$BASE/v2/model-instances/$ID/log-options" | jq -r '
  .workers[] | .restarts[] |
  {restart_count, previous, started_at,
   sources: [.sources[] | select(.available) | {kind, label, id}]}'
```

| `kind` | `label` | 内容 |
|---|---|---|
| `preparation` | Preparation | 模型文件准备、镜像解析、容器创建 |
| `workload` | **Engine** | **vLLM 进程本身：`non-default args`、权重加载、KV 分配、ValueError 全在这里** |

取法（`source` 必须配 `worker_id`，且不能和 `container_name` / `previous` 同用）：

```bash
# 精确取 Engine 日志（真正的报错在这里）
curl -s -b $CK "$BASE/v2/model-instances/$ID/logs" \
  --data-urlencode "source=<sources[].id>" -G -d worker_id=1 -d tail=200

# 按容器名取
curl -s -b $CK "$BASE/v2/model-instances/$ID/logs?container_name=default&tail=200"

# 分页：offset / limit（limit 默认 1000，大日志要翻页才看得全）
curl -s -b $CK "$BASE/v2/model-instances/$ID/logs?offset=0&limit=1000"
```

#### 坑一：`state_message` 常常是空的，别指望它告诉你原因

实例已经 `state=error`，但 `GET /v2/model-instances/{id}` 的 `state_message` 返回**空字符串** `[实测]`
（2026-11-30，192.168.0.21:19980，vLLM 启动失败）。`state_message` 只在部分失败路径下才有值
（如拉镜像失败、路径不存在），**vLLM 自己崩掉不会写进去**。

所以看到 `error` 却 `state_message` 为空，不代表「没有错误信息」，而是要去 Engine 日志里挖。

#### 坑二：真正的报错经常在 `previous: true` 那一轮

`log-options` 可能返回**多轮**记录，`previous=true` 表示上一个容器（本次重启之前的那个）`[实测]`：

```json
{"restarts": [
  {"previous": false, "sources": [...], "lines": 0},     ← 当前轮，可能还没内容
  {"previous": true,  "sources": [...], "lines": 190}    ← 错误现场在这里
]}
```

实测：`previous=false` 那轮 **0 行**，`previous=true` 那轮才 190 行且含 traceback。
**只看当前轮会一无所获**。排障时要把所有轮次都取一遍，从 `previous=true` 开始看。

（注意与上一条的关系：`previous=true` 作为 **logs 接口参数**在实例重建后可能 404，
但 `log-options` 里列出的 previous 轮次的 `source` 仍然可读 —— 两者不是一回事。）

#### 坑三：锚点不能只用 `ValueError`

不同失败模式的错误类完全不同，只 grep `ValueError` 会漏掉一大半 `[实测]`：

| 失败类型 | 真正的锚点 |
|---|---|
| KV/显存不足 | `ValueError: To serve at least one request with the model's max seq len` |
| **GPU 架构不支持** | `torch.AcceleratorError: CUDA error: no kernel image is available for execution on the device` |
| 精度不支持 | `WARNING ... doesn't support torch.bfloat16. Falling back to torch.float16` |
| 镜像/权重问题 | `Failed to pull image` / `Path does not exist` |
| 兜底 | 最后一行 `RuntimeError: Engine core initialization failed` |

**推荐锚点**（一条搞定大部分）：

```bash
grep -nE "ValueError|AcceleratorError|AssertionError|doesn't support|no kernel image|Failed to|RuntimeError" engine.log
```

真实案例：V100（CC 7.0）上跑 vLLM 0.33.0（PyTorch 只支持 CC ≥ 7.5），报的是
`torch.AcceleratorError: CUDA error: no kernel image is available` —— 和显存一点关系都没有，
只 grep `ValueError` 会完全找不到方向，误以为又是 KV 不够。

#### 排障顺序（别再瞎等）

1. `instances list --model <m>` 拿**当前**实例 id —— stop/start 后 id 必变，别用旧的
2. 看 `state`：`running` 就停手（别继续 sleep 等，很多次实例早已 running）；`error` 才需要日志
3. `state_message` 有值就看它，为空直接进下一步
4. `log-options` 取**所有**轮次，优先 `previous=true`
5. 按 source + worker_id 取日志全文（`tail` 别太小，错误可能在几百行前），用上面那组锚点搜

时间参考：vLLM 启动失败从创建到 `state=error` 约 **60 秒**（实测 61s），
之后日志就定格了，随时可取，不必守着。

**不要用 `| grep 关键词` 过滤后只看结果** —— `RuntimeError: Engine core initialization failed`
在 traceback 最后一行，根因在它上面几十行，grep 一个词很容易两者全漏。
先 `tail -40` 看原始尾部，再决定过滤什么。

#### 启动校验失败的两个数字（vLLM 会直接告诉你）

```
ValueError: To serve at least one request with the model's max seq len (8192),
(1.0 GiB KV cache is needed, which is larger than the available KV cache memory (0.83 GiB).
Based on the available memory, the estimated maximum model length is 6816.
```

三句话分别回答：目标 max_len 要多少 KV、实际只给了多少、**在现有预算下最多能支持多少 max_len**。
按这个反推 `util_min = (固定开销 + 单请求KV) / 卡总量`，详见 `vram-budget.md`。

实测样例（hy-mt2-7B-FP8 on L4 23.99 GiB）：权重 7.49 GiB，固定开销实测 8.77 GiB，
8192 需 1.0 GiB KV → 最小 util = (8.77+1.0)/23.99 = **0.407**；util 0.40 差一点就失败，0.45 正常。

### 5.35 建路由不指定 `categories` → 模型在 UI 里凭空消失

`POST /v2/model-routes` 不传 `categories` 就是**空数组** `[]`，后果很隐蔽：

- `/v1/models` 里**正常列出**、`chat` **正常返回 200**
- 但 Web UI 的任何板块（对话 / 语音 / 向量）**都找不到它**
- 前端只按 `categories` 归类，空数组不落入任何 tab

实测：hy-mt2 建路由时漏了 categories，`/v1` 调用完全正常，UI 里查无此模型，
`PUT /v2/model-routes/{id}` 补成 `["llm"]` 后立刻出现 `[实测]`。

与 §5.33 的区别：那条是「改参不重建实例」，这条是「建路由不指定分类」，两者都会让人误判成别的故障。

```bash
# 建时就指定（推荐）
routes create --name <route> --model <model> --categories speech_to_text
# 建完立即核对，空数组就是错的
routes list          # categories 列为 "-" 说明为空
routes get <route>   # 逐条看
```

CLI 的 `--categories` 可重复或逗号分隔；不传时**自动继承目标模型的 categories**，
但模型侧的自动推断本身常是错的（见 `schemas.md` 的 categories 一节），所以关键模型建议显式写。

### 5.36 【2.3.1】给内置后端加版本：**不需要动 runner 目录**（2026-12-07 实测订正）

早期结论写过「版本名必须能在 runner 目录里查到，否则 `pending` + `does not support backend version`」。
**那次是我自己的操作把目录搞乱了**，不是产品约束。正确事实：

| 配置 | 调度是否接受 | 说明 |
|---|---|---|
| `backend=vLLM` + `backend_version=<任意版本名>`（后端里配了 `version_configs`） | ✅ | 只要后端配置里有这个版本就放行，与 runner 目录无关 `[实测]` |
| `backend=vLLM` + `backend_version` 是一个**后端里不存在**的版本 | ❌ `pending` | 这才是那句报错的真实触发条件 |
| 模型级 `image_name`（`backend_version` 为空） | ✅ | `backend_framework_filter` 直接放行（`if backend == CUSTOM or model.image_name: return workers`） |

**实测（2026-12-07）**：把 runner 目录的 custom 源整个清掉、恢复成官方目录（目录里没有 `qwen4`），
模型仍带 `backend=vLLM / backend_version=qwen4-custom` → `models start` 后 **22 秒内 `starting`**、约 4.5 分钟 healthy，
镜像 `63a160daa7b2` 正确，`/v1` 冒烟 200。`[实测]`

真正要注意的是那条 `does not support backend version` 的排查顺序：

1. `GET /v2/inference-backends` 里这个后端的 `version_configs` 是否真有这个**版本名**（注意 `-custom` 后缀，`qwen4` ≠ `qwen4-custom`）；
2. 模型上 `backend` 是否就是这个后端显示名（大小写、内置名 vs `*-custom`）；
3. 模型上**同时**给了 `image_name` 和 `backend_version` → 400（两者互斥）；
4. 以上都对还报这个，才去看 `GET /v2/runner-override-entries`。

**不要为了「保险」去配 custom runner 源**：`/v2/ota-sources/built-in-backend` 的 custom 源是 `source_type=url` 的**整体替代**，
一旦设了就替代官方目录（`official.enabled=false`），而且那个 URL 必须长期可达——183 上临时 `python3 -m http.server` 这种做法会在重启后失效。清空用 `PUT {"custom": null}`。

**统计**：本文件覆盖 37 条坑（§5.1–§5.36，另含 §5.33b）。上线前最容易踩、排查成本最高的六条：§5.19（ModelRoute 决定 `/v1` 可见性）、§5.20（PUT 定位字段）、§5.27（两种 404 要分清）、§5.28（探端点要用真实 id）、§5.36（后端版本不认时的排查顺序）、§5.33b（共卡先调 util 再考虑 claim）。
