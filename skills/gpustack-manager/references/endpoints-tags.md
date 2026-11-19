# GPUStack v2.3.1 端点全表（按 tag）

**何时读这个文件**：要查某个具体端点的 HTTP 方法/路径/查询参数，或确认它属于哪个 tag 时。日常操作先看 `endpoints.md` 的速查表，不够再翻这里。

来源：`/openapi.json`（`info.version = v2.3.1`，203 path / 271 operation / 41 tag）。
标记 **★** = 运行时已验证可用；**⚠️** = OpenAPI 声明但默认部署 404（详见 `endpoints.md` §3）。表内路径省略 base URL。

### 一、Probes（3）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/healthz` | 存活探针，返回 JSON 字符串 `"ok"`，无需鉴权 |
| GET | `/readyz` | 就绪探针，返回 JSON 字符串 `"ok"`，无需鉴权 |
| GET | `/version` | `{"version":"v2.3.1","git_commit":"458030e"}`，无需鉴权 |

### 二、Models（18）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/models` | 列出模型；支持 `state`（`ready\|not_ready\|stopped`）、`search`、`categories`、`cluster_id`、`backend` 过滤；**没有 `name` 参数** |
| POST | `/v2/models` | 创建模型，body = `ModelCreate` |
| GET | `/v2/models/adapters` | LoRA 适配器列表；**`base` 为必填查询参数**，缺了 422 |
| GET | `/v2/models/{id}` | 单个模型 |
| PUT | `/v2/models/{id}` | 更新模型，body = `ModelUpdate`（必填 `source` + `name`）；改 `replicas` 即扩缩/启停 |
| DELETE | `/v2/models/{id}` | 删除模型（连带回收实例） |
| GET | `/v2/models/{id}/dashboard` | (302) Grafana 模型面板 |
| GET | `/v2/models/{id}/instances` | 该模型的实例列表（`{items,pagination}`） |
| **GET** | **`/v2/models/{id}/revisions`** | **v2.3.1 新增**：模型配置版本历史，`{items:[{id,model_id,revision,created_at,created_by}],pagination}`；**`perPage` 默认 20** `[实测]` |
| **GET** | **`/v2/models/{id}/revisions/{revision}`** | **v2.3.1 新增**：单个版本，多一个 `spec`（当时的模型定义快照）`[实测]` |
| **DELETE** | **`/v2/models/{id}/revisions/{revision}`** | **v2.3.1 新增**：删版本 |
| **POST** | **`/v2/models/{id}/rollback-preview`** | **v2.3.1 新增**：预演回滚（对比当前 vs 目标 revision 的 spec 差异） |
| **POST** | **`/v2/models/{id}/rollback`** | **v2.3.1 新增**：回滚到指定 revision |
| **POST** | **`/v2/models/{id}/restart`** | **v2.3.1 新增**：重启模型（比 stop+start 少一次状态机往返） |
| **GET** | **`/v2/models/{id}/cache-metrics`** | **v2.3.1 新增**：KV cache 命中指标。未接 cache service 时返回 `{"available":false,"reason":"The deployment does not use a shared cache service",...}` `[实测]` |
| **POST** | **`/v2/models/export`** | **v2.3.1 新增**：导出模型定义（body = `DeploymentExportRequest`） |
| **POST** | **`/v2/models/import`** | **v2.3.1 新增**：导入模型定义（body = `DeploymentImportRequest`） |
| **POST** | **`/v2/models/spanning-roles`** | **v2.3.1 新增**：预演跨节点角色分配（`SpanningPreview`），需 body |

### 三、Model Instances（11）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/model-instances` | 列出实例；过滤 `id`、`model_id`、`worker_id`、`cluster_id`、`state`、`search` |
| POST | `/v2/model-instances` | 创建实例（正常路径不手动建，由模型副本数派生） |
| GET | `/v2/model-instances/{id}` | 单个实例 |
| PUT | `/v2/model-instances/{id}` | 更新实例 |
| DELETE | `/v2/model-instances/{id}` | 删除实例（调度器会按 `replicas` 重建） |
| GET | `/v2/model-instances/{id}/dashboard` | (302) Grafana 实例面板 |
| GET | `/v2/model-instances/{id}/logs` | (text) 服务日志，流式；参数 `tail`、`follow`、`previous`、`worker_id`、`container_name` |
| **GET** | **`/v2/model-instances/{id}/logs/download`** | **v2.3.1 新增**：日志**打包成 ZIP** 下载（`PK\x03\x04`），不是文本，必须 `-o file.zip` `[实测]` |
| GET | `/v2/model-instances/{id}/log-options` | 可选日志源（worker / 重启轮次 / 容器名），给 `logs` 拼参数用；返回 `{main_worker_id, workers:[{worker_id,name,restarts:[{sources:[{id,worker_id,restart_count,...}]}]}]}` `[实测]` |
| **PUT** | **`/v2/model-instances/{id}/workload-report`** | **v2.3.1 新增**：实例上报内部负载（body 必填） |
| **POST** | **`/v2/model-instances/{id}/stop-confirmation`** | **v2.3.1 新增**：停止前确认（body 必填，用于长任务/流式会话优雅退出） |

### 四、Model Files（6）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/model-files` | 模型文件下载任务；过滤 `state`（`error\|downloading\|ready`）、`source`、`worker_id` |
| POST | `/v2/model-files` | 创建下载任务 |
| GET | `/v2/model-files/{id}` | 单个下载任务 |
| PUT | `/v2/model-files/{id}` | 更新 |
| DELETE | `/v2/model-files/{id}` | 删除（`cleanup_on_delete` 控制是否删磁盘文件） |
| POST | `/v2/model-files/{id}/reset` | 重置下载进度并重下 |

### 五、Workers（8）+ 无 tag 端点（2）★

**坑：`GET /v2/workers`、`GET /v2/workers/{id}` 在 OpenAPI 里 `tags` 为空**，按 tag 遍历会漏 `[openapi]` `[实测]`。v2.2.3 有 3 个无 tag，v2.3.1 减为 2 个（`GET /v2/workers`、`GET /v2/workers/{id}` 已补上 Workers tag，只剩 `POST /v2/workers`、`GET /v2/clusters/{id}/manifests`）`[openapi]`。

| 方法 | 路径 | 用途 | tag |
|---|---|---|---|
| GET | `/v2/workers` | 列出 worker；过滤 `name`、`search`、`uuid`、`me`、`cluster_id` | Workers ★ |
| POST | `/v2/workers` | 创建 worker（手工注册） | *(无)* |
| GET | `/v2/workers/label-options` | **v2.3.1 新增**：集群内已有标签键值与可选值，`[{key:"arch",values:[...]},...]` `[实测]` | Workers ★ |
| POST | `/v2/workers/labels` | **v2.3.1 新增**：批量更新 worker 标签（body = `WorkerLabelsUpdate`） | Workers |
| GET | `/v2/workers/{id}` | 单个 worker；**v2.3.1 起带 `labels` 字段**（`os`/`arch`/`worker-name`） `[实测]` | Workers ★ |
| PUT | `/v2/workers/{id}` | 更新 worker（含 `maintenance.enabled` 维护模式） | Workers |
| DELETE | `/v2/workers/{id}` | 删除 worker | Workers |
| GET | `/v2/workers/{id}/dashboard` | (302) Grafana worker 面板 | Workers |
| GET | `/v2/workers/{id}/privatekey` | 取 worker 的 SSH 私钥（敏感） | Workers |
| GET | `/v2/clusters/{id}/manifests` | 生成 worker 注册/部署清单 | *(无)* |

> **新版 worker 标签**：v2.3.1 引入标签体系（`WorkerLabelOption`/`WorkerLabelsUpdate`/`KnownKeyPublic`/`VocabularyPublic`），配合 `clusters/{id}/topology` 的拓扑词表做拓扑感知调度。默认标签是 `os`/`arch`/`worker-name`。

### 六、GPU Devices（2）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/gpu-devices` | 列出 GPU 卡；过滤 `search`、`cluster_id` |
| GET | `/v2/gpu-devices/{id}` | 单张卡；`id` 是字符串，形如 `<worker_name>:cuda:0`（取自 `gpus list --json` 的 `id`） |

### 七、Clusters（12）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/clusters` | 列出集群（含聚合计数 `workers/ready_workers/gpus/models`、`is_default`） |
| POST | `/v2/clusters` | 创建集群（Docker / Kubernetes provider） |
| GET | `/v2/clusters/{id}` | 单个集群 |
| PUT | `/v2/clusters/{id}` | 更新集群 |
| DELETE | `/v2/clusters/{id}` | 删除集群 |
| POST | `/v2/clusters/{id}/set-default` | 设为默认集群 |
| POST | `/v2/clusters/{id}/worker-pools` | 在该集群下建 worker pool |
| GET | `/v2/clusters/{id}/registration-token` | 取 worker 注册 token（**含明文 token + `server_url` + 镜像地址，敏感**）`[实测]` |
| GET | `/v2/clusters/{id}/dashboard` | (302) Grafana 集群面板 |
| **GET** | **`/v2/clusters/{id}/topology`** | **v2.3.1 新增**：拓扑词表 `{vocabulary:{fields:[{id,name}],known_keys:[{key,vendor,fits,note}]},...}`；known_keys 含 `topology.gpustack.ai/accelerator-domain`、`nvidia.com/gpu.clique` 等 `[实测]` |
| **POST** | **`/v2/clusters/{id}/topology/preview`** | **v2.3.1 新增**：按给定标签预演拓扑分层（body 必填） |
| **POST** | **`/v2/clusters/{id}/topology/locations`** | **v2.3.1 新增**：设置拓扑位置（zone/rack 等，body 必填） |

### 八、Inference Backend（11）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/inference-backends` | 已启用后端，分页 |
| GET | `/v2/inference-backends/list` | 后端配置总表，带 `versions/common_parameters/parameter_format`；**返回 `{items}`，没有 `pagination`** |
| GET | `/v2/inference-backends/all` | **全部**后端（裸数组），含社区后端 |
| POST | `/v2/inference-backends` | 创建后端配置 |
| GET | `/v2/inference-backends/{id}` | 单个后端 |
| PUT | `/v2/inference-backends/{id}` | 更新后端 |
| DELETE | `/v2/inference-backends/{id}` | 删除后端 |
| GET | `/v2/inference-backends/backend_name/{backend_name}` | 按**显示名**取后端（`vLLM` 而非 `vllm`） |
| POST | `/v2/inference-backends/from-yaml` | 用 YAML 建后端 |
| PUT | `/v2/inference-backends/{id}/from-yaml` | 用 YAML 改后端 |
| ⚠️ GET | `/v2/runner-override-entries` | v2.3.1 声明但**运行时 404** |

**v2.3.1 内置后端版本（实测 `backends list`）**：`vLLM 0.33.0`、`SGLang 0.5.23`、`MindIE 2.3.0`、`VoxBox 0.0.21`（v2.2.3 的 vLLM 是 0.25.1）。

**`backend_name` 是自由字符串**：实例上可见 `bge-custom`、`visual-embedding-custom`、`pyannote-diarization:1.0.1-custom` 等自定义后端，不是固定四选一 `[实测]`。

### 九、Model Routes（8）与 Model Route Targets（4）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/model-routes` | 列出模型路由 |
| POST | `/v2/model-routes` | 创建路由 |
| GET | `/v2/model-routes/{id}` | 单个路由 |
| PUT | `/v2/model-routes/{id}` | 更新路由 |
| DELETE | `/v2/model-routes/{id}` | 删除路由 |
| POST | `/v2/model-routes/{id}/add-targets` | 给路由加目标（body 是**裸数组**） |
| GET | `/v2/model-routes/{id}/access` | 路由的访问授权名单 |
| POST | `/v2/model-routes/{id}/access` | 新增访问授权 |
| GET | `/v2/model-route-targets` | 列出路由目标（`state`: `active\|unavailable`） |
| PUT | `/v2/model-route-targets/{id}` | 更新目标 |
| DELETE | `/v2/model-route-targets/{id}` | 删除目标 |
| POST | `/v2/model-route-targets/{id}/set-fallback` | 设为兜底目标 |

> **路由决定 `/v1` 可见性**：`/v1/models` 列的其实是「有 ModelRoute 且 target 就绪」的模型。详见 `schemas.md` §3.8 与 `pitfalls.md`。

### 十、Benchmarks（12）与 Benchmark Profiles（1）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/benchmarks` | 列出压测任务（含 rps/ttft/itl 等指标字段） |
| POST | `/v2/benchmarks` | 创建压测 |
| GET | `/v2/benchmarks/{id}` | 单个压测 |
| PUT | `/v2/benchmarks/{id}` | 更新压测 |
| DELETE | `/v2/benchmarks/{id}` | 删除压测 |
| **GET** | **`/v2/benchmarks/{id}/dashboard`** | **v2.3.1 新增**：(302) Grafana 压测面板 |
| PATCH | `/v2/benchmarks/{id}/state` | 改压测状态（`pending\|queued\|running\|completed\|stopped\|error\|unreachable`） |
| POST | `/v2/benchmarks/{id}/metrics` | 上报指标 |
| **GET/POST** | **`/v2/benchmarks/{id}/results`** | **v2.3.1 新增**：压测结果（`BenchmarkResultPublic`），GET 取、POST 写 |
| GET | `/v2/benchmarks/{id}/logs` | 压测日志（流式） |
| POST | `/v2/benchmarks/export` | 导出压测结果 |
| GET | `/v2/benchmark-profiles/default-config` | 默认压测档位；返回 `{profiles:[{name,description,dataset_profile,...}]}` `[实测]` |

`/v2/benchmark-profiles/default-config` 实测档位：`Max Throughput` / `Throughput` / `Latency` / `Long Context` / `Generation Heavy` 等。压测的 profile 与 dataset 必须配对（见 `pitfalls.md`）。

### 十一、Dashboard（3）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/dashboard` | 集群概览 JSON：`active_models`（含 `resource_claim.vram`）、`resource_counts`、`system_load.current/history` |
| GET | `/v2/dashboard/usage` | 用量列表（**返回 `{items}`，无 `pagination`**） |
| GET | `/v2/dashboard/usage/stats` | 用量统计聚合；实测含 `api_request_history:[{timestamp,value}]` `[实测]` |

### 十二、Usage（14）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/usage/meta` | 可用指标/粒度/分组维度（`input_tokens`、`output_tokens`、`input_cached_tokens`、`api_requests`、`day\|week\|month`…） |
| GET | `/v2/usage/summary` | **`start_date` + `end_date` 必填**（`YYYY-MM-DD`），否则 422 |
| POST | `/v2/usage/breakdown` | 用量明细分组 |
| POST | `/v2/usage/resource/breakdown` | 资源用量分组 |
| POST | `/v2/usage/gpu-instances/breakdown` | GPU 实例用量分组 |
| POST | `/v2/usage/storage/breakdown` | 存储用量分组 |
| **POST** | **`/v2/usage/breakdown/export`** | **v2.3.1 新增**：用量明细导出（Excel）；body = `UsageExportRequest` |
| **POST** | **`/v2/usage/breakdown/export/estimate`** | **v2.3.1 新增**：导出前预估行数/体积 |
| **POST** | **`/v2/usage/gpu-instances/breakdown/export`** | **v2.3.1 新增**：GPU 实例用量导出 |
| **POST** | **`/v2/usage/gpu-instances/breakdown/export/estimate`** | **v2.3.1 新增**：同上预估 |
| **POST** | **`/v2/usage/storage/breakdown/export`** | **v2.3.1 新增**：存储用量导出 |
| **POST** | **`/v2/usage/storage/breakdown/export/estimate`** | **v2.3.1 新增**：同上预估 |
| GET | `/v2/usage/resource-events` | 资源事件流水（分页，`perPage` 默认 **50**） `[实测]` |
| GET | `/v2/usage/resource/meta` | 资源维度元数据 `{creators,instances,volumes,organizations,user_groups}` `[实测]` |

`/v2/usage/summary` 实测返回：`{total_tokens, input_tokens, output_tokens, token_active_users, gpu_hours, instance_hours, storage_gb_days, active_users}` `[实测]`

### 十三、API Keys（4）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/api-keys` | 列出 key；返回 `masked_value`（如 `"Custom API Key"`）、`value: null`、`scope: ["management","inference"]` |
| POST | `/v2/api-keys` | 创建 key（明文只在创建响应里出现） |
| PUT | `/v2/api-keys/{id}` | 更新 key |
| DELETE | `/v2/api-keys/{id}` | 删除 key |

### 十四、Users（10）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/users/me` | 当前用户（`{"username":"admin","is_admin":true,...}`）`[实测]` |
| PUT | `/v2/users/me` | 改自己的资料 |
| GET | `/v2/users` | 列出用户 |
| POST | `/v2/users` | 创建用户 |
| GET | `/v2/users/{id}` | 单个用户 |
| PUT | `/v2/users/{id}` | 更新用户 |
| DELETE | `/v2/users/{id}` | 删除用户 |
| PATCH | `/v2/users/{id}/activation` | 启用/停用 |
| GET | `/v2/users/{id}/memberships` | 所属组织/用户组 |
| GET | `/v2/user-directory` | 用户目录（选择器用） |

### 十五、Auth（13）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/auth/config` | 登录方式探测 `{"external_auth":null,"is_oidc":false,"is_saml":false}`，无需鉴权 |
| POST | `/auth/login` | 本地账号登录（写 `gpustack_session` cookie） |
| POST | `/auth/logout` | 登出 |
| POST | `/auth/update-password` | 改密码 |
| GET | `/auth/oidc/login` | OIDC 跳转 |
| GET | `/auth/oidc/callback` | OIDC 回调 |
| GET | `/auth/saml/login` | SAML 跳转 |
| GET / POST | `/auth/saml/callback` | SAML 回调 |
| GET / POST | `/auth/saml/logout/callback` | SAML 登出回调 |
| GET | `/auth/cas/login` | CAS 跳转（未配置外部认证时 400） |
| GET | `/auth/cas/callback` | CAS 回调 |

> 未配置对应外部 IdP 时，这些端点返回 `400 {"detail":"...not enabled..."}` 而非 404——路径存在、功能未开 `[实测]`。

### 十六、My Models（2）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/my-models` | 当前 principal 可见的模型（受 access policy 过滤） |
| GET | `/v2/my-models/{id}` | 单个可见模型 |

### 十七、Model Sets（2）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/model-sets` | 模型目录（`total:123` 级，跨 2 页）；含 `capabilities/categories/licenses/size` |
| GET | `/v2/model-sets/{id}/specs` | 单个模型集的可部署规格 |

### 十八、Draft Models（1）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/draft-models` | 投机解码草稿模型候选（实测 4 条）`[实测]` |

### 十九、Model Providers（11）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/model-providers` | 列外部模型提供商（当前空） |
| POST | `/v2/model-providers` | 创建提供商 |
| GET | `/v2/model-providers/{id}` | 单个提供商 |
| PUT | `/v2/model-providers/{id}` | 更新 |
| DELETE | `/v2/model-providers/{id}` | 删除 |
| POST | `/v2/model-providers/get-models` | 拉取（未保存的）提供商的模型列表 |
| POST | `/v2/model-providers/{id}/get-models` | 拉取已保存提供商的模型列表 |
| POST | `/v2/model-providers/test-model` | 用临时配置试调模型 |
| POST | `/v2/model-providers/{id}/test-model` | 用已保存配置试调 |
| **POST** | **`/v2/model-providers/test-decision-model`** | **v2.3.1 新增**：试调"决策模型"（路由/判定用途） |
| **POST** | **`/v2/model-providers/{id}/test-decision-model`** | **v2.3.1 新增**：同上，用已保存配置 |

### 二十、Model Evaluations（1）

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/v2/model-evaluations` | 发起模型评测（只有创建，没有列表/查询端点）；GET 返回 **405 Method Not Allowed**（路径存在）`[实测]` |

### 二十一、GPU Instances / Templates / SSH Keys / Volumes（7 + 5 + 5 + 5 + 5 = 27）★

**云主机能力**（K8s/云厂商场景），Docker 集群上实例为空 `{items:[],pagination:{total:0}}` `[实测]`。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/gpu-instances` | 列出 GPU 云主机实例 |
| POST | `/v2/gpu-instances` | 创建 GPU 实例 |
| GET/PUT/DELETE | `/v2/gpu-instances/{id}` | 单个实例 |
| PUT | `/v2/gpu-instances/{id}/stop` | 停止实例（**独立端点**，与模型的 replicas=0 不同） |
| PUT | `/v2/gpu-instances/{id}/start` | 启动实例 |
| GET | `/v2/gpu-instance-types` | 可售规格；**返回 `{items}`，无 `pagination`** |
| POST | `/v2/gpu-instance-types` | 创建规格 |
| PUT | `/v2/gpu-instance-types` | 更新规格 |
| DELETE | `/v2/gpu-instance-types/{name}` | 删除规格 |
| PUT | `/v2/gpu-instance-types/{name}/activate` | 启用规格 |
| PUT | `/v2/gpu-instance-types/{name}/deactivate` | 停用规格 |
| ⚠️ GET | `/v2/gpu-instance-types/aggregated` | v2.3.1 声明但**运行时 404** |
| ⚠️ GET | `/v2/gpu-instance-type-flavors` | v2.3.1 声明但**运行时 404** |
| ⚠️ GET | `/v2/gpu-instance-type-flavors/aggregated` | v2.3.1 声明但**运行时 404** |
| GET/POST | `/v2/gpu-instance-templates` | 实例模板列表/创建（实测有 19 条内置项，如 `ubuntu-24-04`） |
| GET/PUT/DELETE | `/v2/gpu-instance-templates/{id}` | 单个模板 |
| GET/POST | `/v2/gpu-instance-ssh-public-keys` | SSH 公钥 |
| GET/PUT/DELETE | `/v2/gpu-instance-ssh-public-keys/{id}` | 单个公钥 |
| GET/POST | `/v2/gpu-instance-persistent-volumes` | 持久卷 |
| GET/PUT/DELETE | `/v2/gpu-instance-persistent-volumes/{id}` | 单个持久卷 |
| GET/POST | `/v2/gpu-instance-persistent-volume-types` | 持久卷类型 |
| GET/PUT/DELETE | `/v2/gpu-instance-persistent-volume-types/{id}` | 单个类型 |

### 二十二、Cloud Credentials（6）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET/POST | `/v2/cloud-credentials` | 云凭据列表/创建 |
| GET/PUT/DELETE | `/v2/cloud-credentials/{id}` | 单个凭据 |
| GET | `/v2/cloud-credentials/{id}/provider-proxy/{path}` | 透传云厂商 API |

### 二十三、Worker Pools（4）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/worker-pools` | 列出 worker 池（当前空） |
| GET/PUT/DELETE | `/v2/worker-pools/{id}` | 单个池 |

> 创建池走 `POST /v2/clusters/{id}/worker-pools`（在 Clusters tag 下）。

### 二十四、OpenAI-Compatible APIs（15）★

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v1/models` | OpenAI 形态模型列表（**与 `/v2/models` 不同源**） |
| POST | `/v1/chat/completions` | 对话补全 |
| POST | `/v1/completions` | 文本补全 |
| POST | `/v1/responses` | Responses API |
| POST | `/v1/embeddings` | 向量化 |
| POST | `/v1/audio/transcriptions` | 语音转写 |
| POST | `/v1/audio/translations` | 语音翻译 |
| POST | `/v1/audio/speech` | TTS |
| POST | `/v1/images/generations` | 图像生成 |
| POST | `/v1/images/edits` | 图像编辑 |
| POST | `/v1/images/variations` | 图像变体 |
| POST | `/v1/moderations` | 内容审核 |
| POST | `/v1/score` | 打分 |
| **POST** | **`/v1/videos/sync`** | **v2.3.1 新增**：同步视频生成 |
| **POST** | **`/v1/systemone`** | **v2.3.1 新增**：厂商自定义转发端点 |

> 这些端点**只接受 POST**（`/v1/models` 除外），GET 返回 `405 {"detail":"Method Not Allowed"}` `[实测]`。

### 二十五、OpenAI-Compatible APIs (Legacy alias)（9）★

旧前缀 `/v1-openai/*`，参数与 `/v1/*` 一致，仅少了 `audio/translations`、`images/variations`、`moderations`、`score`、`videos/sync`、`systemone`：

| 方法 | 路径 |
|---|---|
| GET | `/v1-openai/models` |
| POST | `/v1-openai/chat/completions` |
| POST | `/v1-openai/completions` |
| POST | `/v1-openai/responses` |
| POST | `/v1-openai/embeddings` |
| POST | `/v1-openai/audio/transcriptions` |
| POST | `/v1-openai/audio/speech` |
| POST | `/v1-openai/images/generations` |
| POST | `/v1-openai/images/edits` |

> 新代码一律用 `/v1/*`；`/v1-openai/*` 只是兼容别名 `[openapi]`。

### 二十六、Rerank（1）★

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/v1/rerank` | 重排（对接重排类模型） |

### 二十七、⚠️ Cache Services（12）/ Cache Service Instances（3）/ Cache Providers（2）

**v2.3.1 新增的整套 KV cache 分层能力，默认部署上运行时全部 404**（未启用）。列在这里是因为 spec 有、文档要能解释「为什么调不通」。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET/POST | `/v2/cache-services` | 缓存服务列表/创建 |
| GET/PUT/DELETE | `/v2/cache-services/{id}` | 单个缓存服务 |
| GET | `/v2/cache-services/{id}/instances` | 该服务的缓存实例 |
| DELETE | `/v2/cache-services/{id}/instances/{instance_id}` | 删缓存实例 |
| GET | `/v2/cache-services/{id}/logs` | 服务日志 |
| GET | `/v2/cache-services/{id}/instances/{instance_id}/logs` | 实例日志 |
| GET | `/v2/cache-services/{id}/models` | 挂在该缓存上的模型 |
| GET | `/v2/cache-services/{id}/dashboard` | (302) Grafana |
| GET | `/v2/cache-services/{id}/metrics` | 缓存指标 |
| GET | `/v2/cache-service-instances` | 缓存实例列表 |
| GET/PUT | `/v2/cache-service-instances/{id}` | 单个缓存实例 |
| GET | `/v2/cache-providers` | 缓存后端厂商（LMCache/NIXL 等） |
| GET | `/v2/cache-providers/{name}` | 按名取厂商 |

### 二十八、⚠️ PD Modes（2）

**Prefill-Decode 分离调度，默认部署运行时 404**。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/v2/pd-modes` | 可用 PD 模式 |
| GET | `/v2/pd-modes/resolve` | 解析某个模型/后端该用哪种 PD 模式 |

### 二十九、⚠️ Benchmark inference proxy（15）

**压测专用的推理代理前缀 `/v2/benchmark-proxy/v1/*`，默认部署运行时 404**（用于压测时绕过路由直打后端并采集细粒度指标）。

| 方法 | 路径 |
|---|---|
| GET | `/v2/benchmark-proxy/v1/models` |
| POST | `/v2/benchmark-proxy/v1/{chat/completions,completions,responses,embeddings,score,moderations,videos/sync,systemone}` |
| POST | `/v2/benchmark-proxy/v1/{audio/transcriptions,audio/translations,audio/speech}` |
| POST | `/v2/benchmark-proxy/v1/{images/generations,images/edits,images/variations}` |

### 三十、⚠️ OTA Sources（5）/ Source Probe（2）

| 方法 | 路径 | 运行时 |
|---|---|---|
| GET/PUT/DELETE | `/v2/ota-sources/{kind}` | `kind` 是枚举（`local` 不合法，422 先于路由校验）；默认部署不可用 |
| GET | `/v2/ota-sources/{kind}/builtin` | 同上 |
| POST | `/v2/ota-sources/{kind}/reload` | 同上 |
| GET/POST | `/v2/source-probe` | v2.3.1 声明但**运行时 404**（模型源可达性探测） |

---
