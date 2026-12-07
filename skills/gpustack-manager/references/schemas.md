# GPUStack 核心 schema 与枚举（schemas）

**何时读这个文件**：拿到响应 JSON 要解释字段含义、判断字段必填/可空、或需要某个枚举的合法取值时。
覆盖 ModelPublic / ModelCreate / ModelUpdate / ModelInstancePublic / ModelInstanceCreate / WorkerPublic / GPUDevicePublic / ModelRoutePublic / ModelRouteTargetPublic，以及 17 个枚举 + 实例状态机。
来源标注：`[openapi]` = 从 `/openapi.json` 的 `components.schemas` 解析；`[实测]` = 真实实例只读响应验证。
版本覆盖：v2.2.0 / v2.2.3 / **v2.3.1**（`components.schemas` 从 278 增至 **451** 个，新增集中在 Cache Services / PD Modes / Topology / Revisions / GPU Instance Types 五块；v2.3.1 增量本体在 §3.10）。
配套文件：`endpoints.md`（路径）、`pitfalls.md`（踩坑）、`curl.md`（片段）。

## 3. 核心 schema 摘要

### 3.1 ModelPublic（GET 返回，36 个字段）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` `name` `created_at` `updated_at` | int / str | 主键与名称、时间戳（required）`[openapi]` |
| `source` | `SourceEnum` | 模型来源，required |
| `huggingface_repo_id` / `huggingface_filename` | str\|null | `source=huggingface` 时用 |
| `model_scope_model_id` / `model_scope_file_path` | str\|null | `source=model_scope` 时用 |
| `local_path` | str\|null | `source=local_path` 时用；**必须是 worker 容器内可见路径** |
| `replicas` | int | 期望副本数（启停开关） |
| `ready_replicas` | int | 就绪副本数 |
| `backend` / `backend_version` | str\|null | 后端**显示名**（`vLLM`）与版本 |
| `backend_parameters` | array\|null | 后端参数；含引号/JSON 的值必须拆成 flag+值两个元素 |
| `gpu_selector` | `GPUSelector` | `{gpu_ids: [..], gpus_per_replica: int}` |
| `worker_selector` | object\|null | 按 label 选 worker |
| `placement_strategy` | `PlacementStrategyEnum` | `spread` / `binpack` |
| `cluster_id` | int\|null | 所属集群（**创建时必填**，见 `pitfalls.md` §5.3） |
| `image_name` `run_command` `env` | — | 自定义镜像/启动命令/环境变量 |
| `categories` | array\<str> | 分类标签（如 `["llm"]`） |
| `access_policy` | `AccessPolicyEnum` | `public` / `authed` / `allowed_principals` |
| `extended_kv_cache` `speculative_config` `lora_list` `distributable` `cpu_offloading` `distributed_inference_across_workers` `restart_on_error` `generic_proxy` | — | 高级特性开关 |
| `owner_principal_id` | int | 属主 |
| `has_stale_lora_instances` | bool\|null | LoRA 实例过期标记 |

> **注意：`ModelPublic` 没有 `state` 字段**（section 里也没有任何 state/state_message）。模型状态只能由 `replicas` vs `ready_replicas` 推导，或去查 `/v2/model-instances` 的 `state` `[openapi]` `[实测]`。

### 3.2 ModelCreate（33 字段）

= `ModelPublic` 去掉 `id/created_at/updated_at/has_stale_lora_instances`，**加上** `enable_model_route`（bool，创建时是否同时建路由）。**required 只有 `source` 和 `name`** `[openapi]`。

实测补充：`cluster_id` 在 schema 里可选，**但不传会 500**（`null value in column "cluster_id" violates not-null constraint`）`[实测]`。

### 3.3 ModelUpdate（32 字段）

= `ModelCreate` 去掉 `enable_model_route`。**required 是 `source` + `name`** `[openapi]`，但这只是 Pydantic 的必填列表——服务端还有一层**按 source 的交叉校验**（见 `pitfalls.md` §5.20）：`source=local_path` 时不带 `local_path` 会 422 `local_path must be provided when source is 'local_path'` `[实测]`。

所以启停/扩缩的最小 body 是 `name` + `source` + `replicas` + **该 source 的定位字段**：

```json
// source=local_path
{"name":"qwen35-9b-local","source":"local_path","local_path":"/mnt/models/Qwen3.5-9B","replicas":0}
// source=huggingface
{"name":"m","source":"huggingface","huggingface_repo_id":"Qwen/Qwen2.5-7B-Instruct","replicas":0}
// source=model_scope
{"name":"m","source":"model_scope","model_scope_model_id":"Qwen/Qwen2.5-7B-Instruct","replicas":0}
```

### 3.4 ModelInstancePublic（41 字段）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` `name` `model_id` `model_name` `created_at` `updated_at` | — | 实例身份；`name` 形如 `<model>-<5位随机>` |
| `state` | `ModelInstanceStateEnum` | 实例状态（9 态，见 §4） |
| `state_message` | str\|null | 状态说明，调度失败原因写在这里 |
| `worker_id` `worker_name` `worker_ip` `worker_ifname` `worker_advertise_address` | — | 落在哪个 worker |
| `port` / `ports` | int / array | 推理端口（如 `40018`） |
| `pid` | int\|null | 推理进程 pid |
| `download_progress` | number\|null | 下载进度 0–100 |
| `resolved_path` | str\|null | 实际加载的模型路径 |
| `backend` / `backend_version` / `api_detected_backend_version` | str | 后端与实际探测到的版本 |
| `injected_backend_parameters` | array\|null | 系统自动注入的参数 |
| `computed_resource_claim` | `ComputedResourceClaim` | `{ram, vram:{vendor: bytes}, offload_layers, total_layers, tensor_split, is_unified_memory}`；vLLM/SGLang 由 `util × 卡总量` 算出，Custom 与 `--omni` 模型按模型文件大小估（见 `vram-budget.md`） |
| `gpu_type` `gpu_indexes` `gpu_addresses` | — | 占用的卡型号/序号/PCI 地址 |
| `distributed_servers` | `DistributedServers` | 多机推理：`mode`（`delegated\|initialize_later\|run_first`）、`subordinate_workers` |
| `restart_count` `last_restart_time` | — | 重启次数与时间 |
| `draft_model_source` `draft_model_download_progress` `draft_model_resolved_path` | — | 草稿模型（投机解码） |
| `mounted_loras` | array\|null | 已挂载的 LoRA |
| `cluster_id` `owner_principal_id` | — | 归属 |

### 3.5 ModelInstanceCreate（38 字段）

= `ModelInstancePublic` 去掉 `id/created_at/updated_at`。**required 只有 `source`、`name`、`model_name`** `[openapi]`。日常不需要直接调用它——实例由模型 `replicas` 派生。

### 3.6 WorkerPublic（31 字段）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` `name` `hostname` `ip` `ifname` `port` | — | 身份与监听地址（`name` 实测是容器主机名 `b09881df3af9`） |
| `state` | `WorkerStateEnum` | `ready` / `not_ready` / `unreachable` / `maintenance` …（9 态） |
| `state_message` | str\|null | 状态原因 |
| `status` | `WorkerStatus`\|null | 实时指标：`cpu{total,utilization_rate}`、`memory{total,used,utilization_rate}`、`swap`、`filesystem[]`、`os`、`kernel`、`uptime`、`gpu_devices[]`、`rpc_servers` |
| `maintenance` | `Maintenance` | `{enabled: bool, message: str}`，PUT 时改它即进入/退出维护 |
| `advertise_address` `proxy_address` | str\|null | worker 对外地址 |
| `labels` | object | 调度用的 label |
| `cluster_id` `worker_pool_id` | int\|null | 归属 |
| `worker_version` `heartbeat_time` `unreachable` | — | 版本、心跳、不可达标记 |
| `provider` `provider_config` `external_id` `ssh_key_id` `provision_progress` | — | 云主机 provisioning 相关 |
| `system_reserved` | `SystemReserved`\|null | 系统预留资源 |
| `me` | bool\|null | 是否当前 principal 的 worker |

> **实测：`state` 有值（`ready`）而 `status` 为 `null`** `[实测]`。CLI 展示 CPU/内存使用率前必须判 `status` 非空，否则会崩。

### 3.7 GPUDevicePublic（22 字段）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | **string** | 形如 `"<worker_name>:<vendor类型>:<index>"`，实测 `b09881df3af9:cuda:0`，**不是整数** |
| `worker_id` `worker_name` `worker_ip` `worker_ifname` `cluster_id` | — | 归属（required） |
| `vendor` `type` `name` | str\|null | 厂商/类型/型号（实测 `nvidia` / `cuda` / `NVIDIA L40`） |
| `index` / `device_index` / `device_chip_index` | int\|null | 单机序号 / 设备号 / 芯粒号 |
| `memory` | `MemoryInfo` | **`{total, used, allocated, utilization_rate, is_unified_memory}`** |
| `core` | `GPUCoreInfo` | `{total, utilization_rate}`（GPU 利用率） |
| `temperature` | number\|null | 温度 |
| `driver_version` `runtime_version` `compute_capability` `arch_family` | str\|null | 驱动/运行时/算力/架构 |
| `uuid` | str\|null | 卡 UUID |
| `network` | `GPUNetworkInfo`\|null | 带宽/互联信息 |

**`memory.used` ≠ `memory.allocated`** `[实测]`：某次快照里 `used=20767047680`（约 19.3 GiB，驱动层实际占用，会随模型加载变化）、`allocated=46374322176`（约 43.2 GiB，调度器认领的 vram claim，与 `/v2/dashboard` 里 `active_models[].resource_claim.vram` 完全一致，不随推理波动）。`allocated` 在 schema 里已标 `deprecated`，但 v2.2.3 仍然返回 `[openapi]`。展示显存时应按用途二选一：看真实占用用 `used`，看「被模型预定」用 `allocated`。

### 3.8 ModelRoutePublic / ModelRouteTargetPublic（决定 `/v1` 能看到什么）

路由不是可选装饰：**`/v1/models` 的内容来自 ModelRoute，不是 Model**（见 `pitfalls.md` §5.19）。

`ModelRoutePublic`（`GET /v2/model-routes` 的元素）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` `name` `created_at` `updated_at` | — | 路由身份；`name` 默认就是 `/v1` 里 `model` 可用的名字 |
| `targets` / `ready_targets` | int | 目标总数 / 就绪目标数；`ready_targets=0` 时 `/v1/models` 不会列出它 `[实测]` |
| `access_policy` | `AccessPolicyEnum` | 默认 `authed`；**不影响 `/v1` 是否列出**（见 `pitfalls.md` §5.19） |
| `created_model_id` | int\|null | 由哪个模型自动创建而来 |
| `effective_name` | str\|null | 实际对外名（叠加 target 的 `overridden_model_name` 后的结果） |
| `categories` `meta` `generic_proxy` `owner_principal_id` | — | 分类 / 元数据 / 通用代理 / 属主 |

`ModelRouteTargetPublic`（`GET /v2/model-route-targets` 的元素）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` `name` `route_id` `route_name` | — | 目标身份；`name` 形如 `<route>-<hash>` |
| `model_id` / `provider_id` | int\|null | 指向本地模型 / 外部 ModelProvider，二选一 |
| `weight` | int | 加权（默认 0，多目标负载均衡用） |
| `overridden_model_name` | str\|null | 覆盖对外模型名（同名多后端时区分） |
| `fallback_status_codes` | array\|null | 触发兜底的状态码 |
| `state` | `TargetStateEnum` | `active` / `unavailable`（模型停了就转 `unavailable`）`[实测]` |

写入用的请求体：

| 端点 | body | 关键点 |
|---|---|---|
| `POST /v2/model-routes` | `ModelRouteCreate` | **required 只有 `name`**；`targets` 是 `ModelRouteTargetUpdateItem` 数组，元素字段 `model_id` / `provider_id` / `weight` / `overridden_model_name` / `fallback_status_codes` / `id` |
| `PUT /v2/model-routes/{id}` | `ModelRouteUpdate` | required `name`；`targets` 传数组从语义上应替换目标集（**未实测**，保守做法是显式调 `add-targets` / 删单个 target） |
| `POST /v2/model-routes/{id}/add-targets` | **裸数组** `[{...}]` | 不是 `{"targets":[...]}`，元素同上 `[openapi]` |

最小可用示例（本地模型）`[实测]`：

```json
POST /v2/model-routes
{"name":"qwen35-9b-local","targets":[{"model_id":2,"weight":1}]}
```

## 4. 枚举

| 枚举 | 取值 | 用在哪 |
|---|---|---|
| `SourceEnum` | `huggingface`、`model_scope`、`local_path` | `ModelCreate/Update/Public`、`ModelFilePublic`。**v2.2.3 没有 `ollama_library`** `[openapi]` |
| `ModelStateFilterEnum` | `ready`、`not_ready`、`stopped` | 仅作 `GET /v2/models?state=` 的**过滤参数**，不是响应字段 `[openapi]` |
| `ModelInstanceStateEnum` | `initializing`、`pending`、`starting`、`running`、`scheduled`、`error`、`downloading`、`analyzing`、`unreachable` | 实例 `state` |
| `PlacementStrategyEnum` | `spread`（打散）、`binpack`（装箱） | 模型调度 |
| `AccessPolicyEnum` | `public`、`authed`、`allowed_principals` | 模型/路由可见性 |
| `WorkerStateEnum` | `not_ready`、`ready`、`unreachable`、`pending`、`provisioning`、`initializing`、`deleting`、`error`、`maintenance` | worker `state` |
| `ClusterStateEnum` | `pending`、`provisioning`、`provisioned`、`ready` | 集群 `state` |
| `ModelFileStateEnum` | `error`、`downloading`、`ready` | 模型文件下载状态 |
| `ModelInstanceProxyModeEnum` | `worker`、`direct`、`delegated`、`tunnel` | 实例访问代理模式 |
| `BenchmarkStateEnum` | `pending`、`queued`、`running`、`completed`、`stopped`、`error`、`unreachable` | 压测状态 |
| `TargetStateEnum` | `active`、`unavailable` | 路由目标状态 |
| `BackendSourceEnum` | `custom`、`built_in`、`community` | 后端来源 |
| `ParameterFormatEnum` | `space`、`equal` | 后端参数拼装格式（`--flag value` vs `--flag=value`） |
| `DistributedServerCoordinateModeEnum` | `delegated`、`initialize_later`、`run_first` | 多机推理协调模式 |
| `SpeculativeAlgorithmEnum` | `eagle3`、`mtp`、`ngram` | 投机解码算法 |
| `ManufacturerEnum` | `amd`、`ascend`、`cambricon`、`hygon`、`iluvatar`、`metax`、`mthreads`、`nvidia`、`thead`、`unknown` | GPU 厂商 |
| `AuthProviderEnum` | `Local`、`OIDC`、`SAML`、`CAS` | 登录方式 |

实例状态机（`ModelInstanceStateEnum` 的 description 原文）`[openapi]`：

```
PENDING → ANALYZING → SCHEDULED → INITIALIZING → DOWNLOADING → STARTING → RUNNING
   ↓ 任一环节失败 → ERROR →（调度器重试）→ 回到 SCHEDULED
   RUNNING 时 worker 失联 → UNREACHABLE
```

---

## 3.10 【v2.3.1 新增】核心 schema

v2.3.1 的 `components.schemas` 从 278 增至 451（+173）。新增里真正会被日常用到的只有下面这几个；其余（Cache Services / PD Modes / GPU Instance Type 细化）在默认部署上端点不可用（见 `pitfalls.md` §5.27），此处只记字段结构备查。

### 3.10.1 ModelRevisionSummary / ModelRevisionPublic

`GET /v2/models/{id}/revisions` 返回 `ModelRevisionSummary`（无 `spec`，列表轻量）：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | int | ✅ | revision 主键 |
| `model_id` | int | ✅ | 所属模型 |
| `revision` | int | ✅ | 版本号（从 1 递增） |
| `created_at` | str | ✅ | 创建时间 |
| `created_by` | int\|null | — | 操作者 |

`GET /v2/models/{id}/revisions/{revision}` 返回 `ModelRevisionPublic`，多一个 **`spec`（object，必填）** = 当时的完整模型定义快照（含 `replicas`）。`[openapi]` `[实测]`

### 3.10.2 ModelRollbackRequest / ModelRollbackPreview

| schema | 字段 | 说明 |
|---|---|---|
| `ModelRollbackRequest` | `target_revision`（int，**唯一必填**） | 回滚目标版本 |
| `ModelRollbackPreview` | `current_revision` / `target_revision` / `current` / `desired` / `changes` / `changed`（全必填） | 回滚预演结果：`changes` 是字段级差异列表，`changed=false` 表示无实际变化 |

### 3.10.3 ModelRestartResult

`POST /v2/models/{id}/restart` 返回，必填 `completed` / `phase` / `spec_digest` / `restarted`；另有 `accepted` / `record_deleted` / `runtime_termination_confirmed` / `observe_url` / `deleted_instances` / `message`。`[openapi]`

注意 `spec_digest`：重启会按当前 spec 重算摘要，digest 变了说明 spec 也被改过（不只是重启）。

### 3.10.4 ModelCacheMetricsPublic

| 字段 | 类型 | 说明 |
|---|---|---|
| `available` | bool | **判空要看这个**，不是看 `instances` |
| `reason` | str\|null | `available=false` 时的原因，如 `The deployment does not use a shared cache service` |
| `window` | int\|null | 统计窗口（秒） |
| `instances` | array | 各实例缓存指标 |

无共享缓存时整体返回 `{"available":false,"reason":"...","window":null,"instances":[]}`——**2xx 正常返回**，不是错误。`[openapi]` `[实测]`

### 3.10.5 WorkerLabelOption / WorkerLabelsUpdate

| schema | 字段 | 说明 |
|---|---|---|
| `WorkerLabelOption` | `key`（str，✅）、`values`（array，✅） | `GET /v2/workers/label-options` 的返回项：集群内已有标签键及可选值 |
| `WorkerLabelsUpdate` | `worker_ids`（array，✅）、`labels`（object，✅） | `POST /v2/workers/labels` 的 body：批量给多个 worker 打标签 |

`WorkerPublic` 自 v2.3.1 起新增 `labels` 字段，默认值 `{"os":"linux","arch":"amd64","worker-name":"<name>"}` `[实测]`。

### 3.10.6 TopologyViewPublic（集群拓扑）

必填 `vocabulary` / `layers` / `workers` / `tree`；可选 `total_workers` / `unclassified_workers` / `suggestions`。

- `vocabulary`（`VocabularyPublic`）= 拓扑**词表**：`fields`（如 Zone / Rack 的层级定义）+ `known_keys`（现有标签键，含 `vendor` / `fits` / `note`）
- `tree`（`TopologyDomainPublic`）= 实际拓扑树
- `unclassified_workers` > 0 说明有 worker 没打拓扑标签，拓扑感知调度不会用到它们

常见 `known_keys`：`topology.gpustack.ai/accelerator-domain`（NVLink/HCCS/UB 域，需手工填）、`nvidia.com/gpu.clique`（驱动写入）、`network.topology.nvidia.com/accelerator`、`accelerator.topograph.run/domain`。`[openapi]` `[实测]`

### 3.10.8 InferenceBackendPublic / VersionConfig（后端与版本）

`GET /v2/inference-backends` 的元素。**版本配置就是「镜像 + 入口 + 执行命令」三件套**，UI 的「编辑后端 → 添加版本」写的就是它。

| 字段 | 说明 |
|---|---|
| `id` `backend_name` `is_built_in` `enabled` | 身份；内置四个是 `vLLM` / `SGLang` / `MindIE` / `VoxBox`，其余都是 `*-custom` |
| `backend_source` | `built_in` / `custom` |
| `default_version` | 不传 `--backend-version` 时用它 |
| `default_backend_param` / `default_run_command` / `default_entrypoint` | 后端级默认值 |
| `version_configs` | `{版本名: VersionConfig}`，**版本名必须 `-custom` 结尾**（内置后端同样规则，否则 400） |

`VersionConfig`：`image_name`、`run_command`（执行命令模板，端口等靠变量注入）、`entrypoint`（覆盖镜像入口，vLLM 家族填 `vllm serve`）、`custom_framework`（cuda / rocm / cann / dtk…，要与 worker 加速器一致）、`env`、`built_in_frameworks`（内置版本非空，带了它 `run_command` 不生效）、`source_name` / `source_type`。

模板变量：`{{model_path}}` `{{worker_ip}}` `{{port}}` `{{model_name}}` `{{gpu_count}}` `{{gpu_ids}}` `{{env.XXX}}`。

**版本就是镜像的唯一来源**：调度只要 `backend` + `backend_version` 能在 `version_configs` 里命中就放行，镜像取自该版本的 `image_name`；runner 目录只在没有 `image_name` 的内置版本上起作用，自定义版本不需要登记（见 `pitfalls.md` §5.36）。

### 3.10.7 未启用的新能力（只备查，端点默认 404）

| schema | 用途 |
|---|---|
| `CacheServicePublic` / `CacheServiceConfig` / `CacheProvider*` | KV cache 分层服务（provider_name / worker_selector / config / healthy / restart_on_error） |
| `PDMode` | PD 分离模式（name / backends / gpu_filters / transport / roles / cache_services / router / kv_lease / transfer_metrics / pairing） |
| `GPUInstanceTypeAccelerator*` / `GPUAggregatedInstanceTypeFlavorPublic` | GPU 云主机规格细化（按 accelerator 切片） |
| `UsageExportRequest` / `UsageExportSheet` / `UsageExportEstimateResponse` | 用量导出（`start_date`+`end_date` 必填，可多 sheet 分表） |
| `DeploymentExportRequest` / `DeploymentImportRequest` / `DeploymentImportResult` | 模型定义导入导出（按 `ids` + `cluster_id` 选范围） |

> `UsageExportRequest` 与 `DeploymentExportRequest` 对应的 `/v2/usage/*/export` 与 `/v2/models/export|import` **运行时可用**；`CacheService*` / `PDMode` 对应端点不可用。

---

**统计**：本文件覆盖 10 个核心 schema 摘要 + 8 组 v2.3.1 新增 schema（含 InferenceBackend / VersionConfig）+ 17 个枚举 + 1 张实例状态机。

## categories：UI 板块归属（自动推断，经常错）

`categories` 同时存在于 **模型** 和 **路由** 上，**UI 读路由的那个**。它决定模型在界面上归到哪个板块
（对话 / 语音 / 向量…），不影响 `/v1` 能不能调——所以模型在 `/v1/models` 里可见、但对话页找不到，
通常就是这里错了。

实测已知取值（`items.type=string`，自由字符串，**无强制枚举，写错不报错只是不显示**）：

| 值 | 适用 |
|---|---|
| `llm` | 对话 / 文本生成 |
| `speech_to_text` | ASR、语种识别、说话人分离、语音增强 |
| `embedding` | 向量模型 |
| `reranker` | 重排模型 |
| `image` | 图像生成 |

**默认值是模型创建时自动推断的，小模型经常推断成 `llm`** `[实测]`：mms-lid-256（语种识别）、
elgekai-omniasr（ASR）、nemotron-3-diarization（说话人分离）、redimnet2-b6（声纹）、
enhancer_stage2（语音增强）五个全被写成 `llm`，于是都挤在对话板块。同一个模型在另一套集群上
也被推断成 `llm`，说明这是 gpustack 的稳定行为，不是偶发。

```bash
# 查
python3 scripts/gpustack.py --json raw GET /v2/model-routes   | jq -r '.items[] | [.id,.name,(.categories//[]|join(","))] | @tsv'

# 改：PUT 必须同时带 name + categories + **targets**
python3 scripts/gpustack.py raw PUT /v2/model-routes/<id> \
  --data '{"name":"<route>","categories":["speech_to_text"],"targets":[{"model_id":<id>,"weight":1}]}'
```

两个坑：

1. **`targets` 必须带**。PUT 是整体替换语义，只发 `{name, categories}` 会把路由的 target 清空，
   模型立刻从 `/v1` 掉线。
2. **PUT 后 `ready_targets` 会短暂变 0**，约 10–30 秒回到 `1/N`。此时 target 的 `state` 已是 `active`、
   直连端口也正常——别据此判定改坏了。
