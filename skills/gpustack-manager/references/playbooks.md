# 典型任务剧本（playbooks）

**何时读这个文件**：要执行一个完整的运维动作序列（部署 / 改参 / 排障 / 暴露推理 / 回滚 / 打标签 / 发 key）时。
每条剧本都可直接复制执行，括号与「实测」标注是已验证的结论。

主文件 `SKILL.md` 只放「命令是什么」和「怎么判断」，具体操作序列在这里。

## 4.1 部署 HuggingFace 模型（完整序列）

```bash
# 1) 先 dry-run 看请求体，再去掉 --dry-run 执行（cluster_id 由 CLI 自动解析为默认集群）
python3 scripts/gpustack.py models create --dry-run \
  --name qwen3-8b --source huggingface --hf-repo-id Qwen/Qwen3-8B \
  --backend vLLM --replicas 1 --gpu-selector '{"gpus_per_replica": 1}' \
  --backend-parameter "--max-model-len 8192"

# 2) 轮询实例直到 running（见 4.4）；就绪后先建 route 再冒烟（没路由 /v1 看不到模型，见 4.7）
python3 scripts/gpustack.py routes create --name qwen3-8b --model qwen3-8b
python3 scripts/gpustack.py --timeout 120 chat --model qwen3-8b --prompt "1+1=?" --max-tokens 32
```

状态机：`pending` → `scheduled` → `downloading` → `starting` → `running`。`downloading` 阶段 `download_progress` 可能已是 100 而 `state` 仍是 `downloading`（状态机滞后，别判失败）；`starting` 阶段大模型加载权重实测要 3~10 分钟。

## 4.2 部署本地模型（local_path）

```bash
# 前提：worker 容器挂载了模型目录（见 `pitfalls.md` §5.15）
python3 scripts/gpustack.py models create \
  --name qwen35-9b-local --source local_path --local-path /mnt/models/Qwen3.5-9B \
  --backend vLLM --replicas 1 \
  --gpu-selector '{"gpus_per_replica": 1}'
```

`--gpu-selector` 建议显式给，否则调度器仅按显存需求自行挑卡，放置不稳定。

**不要硬编码 `--backend-version`**：不传就取该后端的 `default_version`（v2.2.3 的 vLLM 是 `0.25.1`，v2.3.1 是 `0.33.0`）。需要钉版本时先 `backends list` 查当前值。

## 4.3 扩缩容 / 停机 / 恢复 / 改参

```bash
python3 scripts/gpustack.py models scale qwen3-8b -r 2    # 扩到 2 副本；stop 即 replicas=0
python3 scripts/gpustack.py models start qwen3-8b -r 1    # 恢复：重建实例，实例 id 会变

# 改后端参数（先看清现有 backend_parameters / env / gpu_selector）
python3 scripts/gpustack.py models get <model>
python3 scripts/gpustack.py models update <model> \
  --backend-parameter "--max-model-len 262144" \
  --backend-parameter "--gpu-memory-utilization 0.68" \
  --env VLLM_MEMORY_PROFILER_ESTIMATE_CUDAGRAPHS=0 --dry-run
python3 scripts/gpustack.py models stop  <model>        # ← PUT 不重建实例，必须 stop+start
python3 scripts/gpustack.py models start <model> -r 1
python3 scripts/gpustack.py instances logs <新id> --tail 300 | grep -E "gpu_memory_utilization|Available KV cache"

# 就绪度以 ready_replicas/replicas 为准
python3 scripts/gpustack.py --json models list | jq -r '.items[] | "\(.name)\t\(.ready_replicas)/\(.replicas)"'
```

**`PUT /v2/models/{id}` 只改数据库记录，不重建运行中的实例** `[实测]`：改完 `models get` 立刻显示新值，
但实例日志里的 `non-default args` 还是旧的，很容易误判「参数没生效」。`--backend-parameter ""` 表示显式清空。

要「显存尽量小但保住 N tokens 单请求」时，vLLM 的 `ValueError` 会直接给出两个边界数字（单请求 KV 需求、固定开销），下界 = `(固定开销 + 单请求KV) / 卡总显存`。

**要给共卡腾地方，先调后端自己的显存参数**（vLLM/SGLang 的 `--gpu-memory-utilization`），claim 会自动跟着变；多模型同卡算 `sum(claim) ≤ 卡总显存`，否则调度器判超订（`nvidia-smi` 有空闲也没用）。
注意两类**参数改不动 claim**、只能手改 `computed_resource_claim` 的情况：Custom 自建镜像、`--omni` 扩散模型。
小模型还要注意 `max_model_len` 默认值（ASR 默认 65536 会吃掉 7 GiB KV）。
**完整公式、对照表、长请求验收脚本见 `references/vram-budget.md`。**

## 4.4 实例日志排障

```bash
# 按模型名定位实例（stop/start 后 id 会变，别用旧 id）
python3 scripts/gpustack.py --json instances list --model qwen3-8b \
  | jq -r '.items[] | "\(.id)\t\(.state)\t\(.worker_name)\t\(.port)"'

# 拉日志（--tail 按日志块返回，要精确行数就接 | tail -n；--follow 持续跟踪）
python3 scripts/gpustack.py instances logs <id> | tail -n 200
```

判读顺序：

1. `state=pending` → 读 `state_message`，通常是 `No suitable workers` / `Matched 0/1 workers by READY status`，属调度问题。
2. `state=scheduled` 但容器一直起不来 → 查 worker 是否挂了 `docker.sock`（`pitfalls.md` §5.15）。
3. `state=starting` 超过十分钟 → 看日志里 vLLM 是否在加载权重/编译；`Loading weights took …` 属正常。
4. `state=running` 但 `/v1` 报错 → 先确认模型名与 `/v1/models` 是否一致，再直接打实例。

## 4.5 worker 维护

```bash
python3 scripts/gpustack.py workers maintenance 1 --enable  --message "换驱动"
python3 scripts/gpustack.py workers maintenance 1 --disable

python3 scripts/gpustack.py --json workers list \
  | jq -r '.items[] | "\(.name)\t\(.state)\tmaintenance=\(.maintenance.enabled)"'
```

维护模式是**线上影响**操作：该节点不再调度新实例，其上现有推理会中断。执行前用 `instances list` 确认影响面，并取得人类确认。`--message` 会写进维护原因，排障时有用。

## 4.6 冒烟测试

```bash
python3 scripts/gpustack.py chat --model qwen3-8b --prompt "用一句话说明你是谁" --max-tokens 64
python3 scripts/gpustack.py --json chat --model qwen3-8b --prompt "hi" | jq -r '.choices[0].message.content'
python3 scripts/gpustack.py chat --model qwen3-8b --prompt "写三行诗" --stream
python3 scripts/gpustack.py --json embeddings --model <embedding-model> --input "hello" | jq '.data[0].embedding | length'
```

冒烟前确认两件事：`/v1/models` 与 `/v2/models` **不同源**；且 `/v1` 只暴露**有 model route** 的模型。实测模型 `1/1 ready`、实例 `running`，没建路由时 `/v1/models` 仍是 `{"data":[]}`、`chat` 报 `404 Model not found`——先查实例状态再查路由（见 4.7），别以为模型名写错。

## 4.7 部署后对外暴露推理（model route）

`/v1` 不进 `routes` 就看不到模型：**模型 ready ≠ 可推理**。完整链路：

```bash
# 1) 等 ready：副本就绪数追上总副本数，实例 running
python3 scripts/gpustack.py --json models list | jq -r '.items[] | "\(.name)\t\(.ready_replicas)/\(.replicas)"'
python3 scripts/gpustack.py --json instances list --model qwen3-8b | jq -r '.items[] | "\(.id)\t\(.state)"'

# 2) 建路由把模型挂到 /v1（--dry-run 先看请求体）
#    --categories 决定 UI 归到哪个板块；不传会继承目标模型的值，但模型本身常是错的
python3 scripts/gpustack.py routes create --dry-run --name qwen3-8b --model qwen3-8b --weight 1
python3 scripts/gpustack.py routes create --name whisper-v3 --model whisper-large-v3 \
  --categories speech_to_text --weight 1

# 3) 核对：routes get 看 targets/ready_targets；/v1/models 看可见性
python3 scripts/gpustack.py routes get qwen3-8b
curl -s -H "Authorization: Bearer $GPUSTACK_API_KEY" "$GPUSTACK_BASE_URL/v1/models" | jq -r '.data[].id'

# 4) 冒烟；下掉路由模型立即从 /v1 消失
python3 scripts/gpustack.py --timeout 120 chat --model qwen3-8b --prompt "1+1=?" --max-tokens 32
python3 scripts/gpustack.py routes delete qwen3-8b --yes
```

实测：建路由前 `/v1/models` 为空、chat 404；建完立刻列出并 chat 成功。路由关键字段 `name` / `targets` / `ready_targets` / `access_policy`——`ready_targets=0` 说明目标模型没就绪。

**建路由必须指定 `--categories`。** 它决定 UI 把模型归到哪个板块，**漏了就是空数组**——
模型在 `/v1/models` 里正常可见、能调用，但界面任何板块都找不到它，极难排查。

```bash
# 推荐：显式指定
python3 scripts/gpustack.py routes create --name <route> --model <model> --categories speech_to_text
# 不传时自动继承目标模型的 categories（但模型侧本身常是错的，见 schemas.md）
python3 scripts/gpustack.py routes create --name <route> --model <model>
# 显式留空（少见）
python3 scripts/gpustack.py routes create --name <route> --model <model> --no-inherit-categories
```

取值：`llm` / `speech_to_text` / `reranker` / `embedding` / `image`（自由字符串，写错不报错只是不显示）。
改已有路由用 `raw PUT /v2/model-routes/{id}`，**必须同时带 name + categories + targets**，
漏 `targets` 会把路由清空。完整说明见 `references/schemas.md` 的「categories」一节。

## 4.8 全量巡检

```bash
for c in clusters list models list instances list workers list gpus list; do
  echo "== $c"; python3 scripts/gpustack.py $c; done

# 用量：CLI 缺省取最近 30 天；显式区间更可控
python3 scripts/gpustack.py usage summary --start-date 2026-10-20 --end-date 2026-11-19

# GPU 显存占用（字节 → GiB）
python3 scripts/gpustack.py --json gpus list \
  | jq -r '.items[] | "\(.worker_name)\t\(.index)\t\(.name)\t\((.memory.allocated/1073741824|floor))/\((.memory.total/1073741824|floor))GiB"'
```

## 4.9 指定某张卡部署 / 登记模型文件

```bash
# 1) 找出空闲卡（allocated=0 且利用率低）；id 形如 <worker_name>:cuda:<idx>
python3 scripts/gpustack.py --json gpus list \
  | jq -r '.items[] | select(.memory.allocated==0) | "\(.id)\t\(.name)\t\(.memory.used)"'

# 2) 用 gpu_ids 把模型钉到指定卡（实测：实例 gpu_indexes 就是这张卡）
python3 scripts/gpustack.py models create --name probe-pin \
  --source local_path --local-path /mnt/models/<dir> --backend vLLM \
  --gpu-selector '{"gpu_ids":["<worker>:cuda:<idx>"]}' --replicas 1

# 3) 核对落点：worker_name + gpu_indexes
python3 scripts/gpustack.py --json instances list --model probe-pin \
  | jq -r '.items[] | "\(.state)\t\(.worker_name)\t\(.gpu_indexes)"'

# 4) 登记模型文件（先查再建，见 4.9.1）
python3 scripts/gpustack.py model-files create --source local_path \
  --local-path /mnt/models/<dir> --worker-id <worker_id>
python3 scripts/gpustack.py model-files get <id>        # 看 state / state_message / size
python3 scripts/gpustack.py model-files delete <id> --yes
```

### 4.9.1 部署前先查「已登记模型文件」（别靠翻磁盘猜）

**`models list` 只列模型定义，不列磁盘上有什么。** 判断某个模型文件能不能直接拿来部署，
唯一权威入口是 `model-files`——名字叫「下载任务」，实际是**模型文件登记表**，`local_path` 来源也在这里。

```bash
# 一眼看全：路径 / 状态 / 大小 / 绑定的 worker
python3 scripts/gpustack.py --json model-files list \
  | jq -r '.items[] | [.id, .source, .local_path, .state, ((.size//0)/1073741824|floor|tostring)+"GiB"] | @tsv'

# 单个文件的详情：resolved_paths 是容器内实际可见路径，worker_id 决定能在哪台机器上部署
python3 scripts/gpustack.py --json model-files get <id>

# 登记 / 删除
python3 scripts/gpustack.py model-files create --source local_path \
  --local-path /mnt/models/<dir> --worker-id <worker_id>
python3 scripts/gpustack.py model-files delete <id> --yes
```

| `state` | 含义 | 能不能部署 |
|---|---|---|
| `ready` | 文件已就绪，`size` 已回填 | ✅ 可以直接 `models create --local-path <local_path>` |
| `downloading` | 正在下载（`download_progress` 可能已 100 但仍滞后） | ⏳ 等，别此时建模型 |
| `error` | 路径不存在 / 下载失败，看 `state_message` | ❌ 先修文件或重新登记 |

**`worker_id` 别忽略**：按 `(local_path, worker_id)` 去重，一条 ready 只代表**那一台**可见；换 worker 部署同路径仍会卡 `scheduled`。

## 4.10 跑一个非内置镜像：先加「版本」，不要先建后端

**判据只有一条：引擎是不是内置的那四个？**

| 情况 | 做法 |
|---|---|
| vLLM / SGLang / MindIE / VoxBox **的新镜像、新版本** | 在**对应内置后端**里加一个**版本**（本节 A） |
| 社区/第三方自成体系的引擎（bge、visual-embedding、pyannote-diarization、自研服务） | 才**新建自定义后端**（本节 B） |

反过来做的两个典型后果：新版模型挂在自定义后端上，走不到内置后端的参数拼装（`--tensor-parallel-size`、speculative、kv 参数都得自己写全）；UI 上还会多出一张和内置后端长得一样的卡片，容易和真正的自定义引擎混淆。

### A. 给内置后端加版本（最常见）

```bash
# 0) 先看这个后端已有哪些版本（版本名、镜像、入口、执行命令）
python3 scripts/gpustack.py backends versions vLLM

# 1) 加版本：版本名必须以 -custom 结尾（服务端硬校验）
python3 scripts/gpustack.py backends add-version vLLM qwen4-custom \
  --image-name docker.1ms.run/vllm/vllm-openai:qwen4 \
  --entrypoint "vllm serve" \
  --run-command "{{model_path}} --host {{worker_ip}} --port {{port}} --served-model-name {{model_name}}" \
  --dry-run        # 先看请求体，再去掉 --dry-run

# 2) 部署：image_name 必须为空（与 backend_version 互斥）
python3 scripts/gpustack.py models create --name <模型名> --source local_path --local-path /mnt/models/<dir> \
  --backend vLLM --backend-version qwen4-custom \
  --gpu-selector '{"gpu_ids":["<worker>:cuda:<idx>"]}' --replicas 1
python3 scripts/gpustack.py models stop <模型名> && python3 scripts/gpustack.py models start <模型名> -r 1
```

三个必守点：

- **版本名 `-custom` 后缀**：内置后端同样规则，`qwen4` 会被 400 拒绝。
- **执行命令模板**：只有非内置版本（`built_in_frameworks is None` 且 `run_command` 非空）才会用它拼命令行，模板变量见 `schemas.md`。
- **镜像名就写在这里**：部署时模型只给 `backend` + `backend_version`，镜像完全由版本配置决定。**不需要动 runner 目录**（早期版本这里写错过，见 `pitfalls.md` §5.36）——目录只有在你确实想换掉内置 runner 时才碰。

### B. 自定义后端（非内置引擎）

GPUStack 允许把自建镜像注册成后端（`backend_name` 是自定义名，**同样必须 `-custom` 结尾**）。管理面只关心三件事：**版本→镜像映射、镜像在不在目标 worker 上、跑起来落在哪张卡**。

```bash
# 1) 有哪些自定义后端、每个版本对应哪个镜像
python3 scripts/gpustack.py --json raw GET /v2/inference-backends \
  | jq -r '.items[] | "\(.id)\t\(.backend_name)\t\(.version_configs|keys|join(","))"'
python3 scripts/gpustack.py --json raw GET /v2/inference-backends/<id> \
  | jq -r '.version_configs | to_entries[] | "\(.key)\t\(.value.image_name)\t\(.value.run_command)"'

# 2) 部署：--backend 传 backend_name，--backend-version 传 version_configs 的 key
#    映射里没有的镜像名，用 --image-name 覆盖
python3 scripts/gpustack.py models create --name <model> \
  --source local_path --local-path /mnt/models/<dir> \
  --backend <backend_name> --backend-version <version> \
  --gpu-selector '{"gpu_ids":["<worker>:cuda:<idx>"]}' --replicas 1

# 3) 核对落点与状态
python3 scripts/gpustack.py --json instances list --model <model> \
  | jq -r '.items[] | "\(.state)\t\(.worker_name)\t\(.gpu_indexes)"'
```

三条管理事实：镜像名只来自后端配置（`version_configs[version].image_name`）；worker 本地没有会尝试拉取，拉不到则 `error` 并反复重试；服务由后端自己的 `run_command` 启动（端口经 `{{port}}` 注入），起来后同样要建 route。**判定能不能部署** = 版本映射 + 目标 worker 的 `docker images`，对得上就能起。

新建后端用 `POST /v2/inference-backends`，`version_configs` 里每项是 `{image_name, run_command, entrypoint, custom_framework, env}`；`custom_framework` 要与 worker 的加速器一致（cuda / rocm / cann / dtk…），否则同样会被过滤。

> 模型级 `image_name`（不经版本）也能跑，但它与 `backend_version` **互斥**（`400 Cannot set both a custom image and a backend version`），且拿不到内置后端的参数拼装。只适合临时验证。

模型文件唯一键 `(local_path, worker_id)`：重复登记 **409**，路径不存在 → `state=error`。收尾顺序：**先删 route（对外断流）再删 model**，否则调用方会先 404。

## 4.11 【v2.3.1】模型版本、回滚与重启

```bash
# 版本历史（perPage 默认 20）与单个版本的完整 spec（含当时的 replicas）
python3 scripts/gpustack.py raw GET /v2/models/1/revisions | jq -r '.items[]|"\(.revision)\t\(.created_at)"'
python3 scripts/gpustack.py raw GET /v2/models/1/revisions/1 | jq -r '.spec'

# 回滚：先预演差异（changed=false 说明无变化），再执行；回滚后实例重建、id 会变
python3 scripts/gpustack.py raw POST /v2/models/1/rollback --data '{"target_revision":1}'
# 重启（比 stop+start 少一次状态机往返；spec_digest 变了说明 spec 也被改过）
python3 scripts/gpustack.py raw POST /v2/models/1/restart
```

**回滚把 `spec` 整体切回旧 revision，而 `replicas` 就在 spec 里**——回滚到"当时 3 副本"的版本会把副本数一起改回 3。执行前必须先 `rollback-preview` 看 `changes`。

## 4.12 【v2.3.1】worker 标签与集群拓扑

```bash
# 标签键与可选值 / 某 worker 当前标签（v2.3.1 起 WorkerPublic 带 labels）
python3 scripts/gpustack.py raw GET /v2/workers/label-options | jq -r '.[]|"\(.key)\t\(.values|join(","))"'
python3 scripts/gpustack.py raw GET /v2/workers/8 | jq -r '.labels'
python3 scripts/gpustack.py raw POST /v2/workers/labels \
  --data '{"worker_ids":[8],"labels":{"topology.gpustack.ai/accelerator-domain":"nvlink-0"}}'

# 集群拓扑：返回「词表」不是实例数据；unclassified_workers>0 说明拓扑调度用不上那些 worker
python3 scripts/gpustack.py raw GET /v2/clusters/1/topology \
  | jq -r '.vocabulary.known_keys[].key, .total_workers, .unclassified_workers'
```

默认标签只有 `os`/`arch`/`worker-name`。常见拓扑键：`topology.gpustack.ai/accelerator-domain`（NVLink/HCCS/UB 域，需手工填）、`nvidia.com/gpu.clique`（驱动写入）。

## 4.13 API key 的三种维度（scope / 时效 / 模型白名单）

```bash
api-keys create --name ci-infer --scope inference --expires-in 86400   # 调用型，24h 过期
api-keys create --name ops-mgmt  --scope management                    # 平台管理型（打 /v1 会 403）
api-keys create --name root-key  --scope '*'                          # 全权限
api-keys create --name custom-1  --scope inference --custom my-secret-123   # 自定义明文
api-keys create --name app-a     --scope inference --allowed-model-names m1 m2  # 模型白名单（多选）
```

实测权限边界：`scope=inference` 打 `/v2/*` **403**、`scope=management` 打 `/v1/*` **403**、`scope=*` 全通；`expires_in=60` 60s 后 **401**；`custom=<明文>` 用自己的值（`is_custom=true`，`masked_value=Custom API Key`）；`allowed_model_names` 命中白名单 200、否则 **403 `Not allowed to access model <name>`**。

注意：`allowed_model_names` **不过滤 `/v1/models` 列表**（仍列全部），只在调用时拦截——别用列表判断授权。
