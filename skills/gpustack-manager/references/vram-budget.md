# 显存预算与参数反推（vLLM 后端）

目标形态：「显存尽量小，但必须保 N tokens 的**单个请求**」。

vLLM 启动时会做这个校验，不满足直接 `ValueError` 起不来，所以有两个硬边界要算清 `[实测]`。

## 边界一：单请求需要多少 KV

日志里报得很直白——不满足时给的就是这个数：

```
ValueError: To serve at least one request with the model's max seq len (262144),
(8.33 GiB KV cache is needed, which is larger than the available KV cache memory (4.85 GiB).
Based on the available memory, the estimated maximum model length is 148960.
```

## 边界二：固定开销不随 gpu_memory_utilization 变化

权重 + 激活 + CUDA graph，三者在日志的 `Actual usage is ...` 一行里齐给：

```
Actual usage is 21.65 GiB for consumed memory (weights + non-torch),
1.88 GiB for peak activation, and 0.04 GiB for CUDAGraph memory.
```

## 下界公式

```
util_min = (固定开销 + 单请求KV) / 卡总显存
         = (21.65 + 1.88 + 8.33) / 47.38 ≈ 0.673   → 取 0.68 留 4% 余量
```

## 实测对照（L40 49G，27B NVFP4，vLLM 0.33.0）

| util | KV cache | 可容 tokens | 262144 并发 | 结果 | 卡上占用 |
|---|---|---|---|---|---|
| 0.90 | 18.76 GiB | 589,070 | 2.25x | 正常 | 43044 MiB |
| 0.75 | 12.01 GiB | 376,643 | 1.44x | 正常 | — |
| **0.68** | **8.69 GiB** | **272,690** | **1.04x** | **正常（最省）** | **32058 MiB** |
| 0.60 | 4.85 GiB | — | — | **ValueError 起不来** | — |

`1.04x` 是临界：只够一个满长度请求，再多 4% 余量。再往下压必然起不来。

## 配套参数

`--max-num-seqs 1` 是「只保一个请求」的直接表达，并发钉死 1 则 KV 只需撑住单条：

```
--max-model-len <N> --gpu-memory-utilization 0.68
--max-num-seqs 1 --max-num-batched-tokens 4096
--enable-prefix-caching                 # 保留：长上下文复用收益最大
env: VLLM_MEMORY_PROFILER_ESTIMATE_CUDAGRAPHS=0
```

- 去掉 `--enable-chunked-prefill`：`max-num-seqs=1` 且 batched 已限死时它不带来收益，只多一层调度开销。
- `VLLM_MEMORY_PROFILER_ESTIMATE_CUDAGRAPHS=0` 关掉 vLLM 额外的 CUDA graph 显存估算
  （日志提示 `0.9` 实际等价 `0.894`），预算更贴近真实需求，才能把 util 压到 0.68 这一档。
- 不同量化/不同卡的总量不同，**公式照套、数值重算**，别把 0.68 当通用值。

## 验收：打真请求，不看日志判断

`Maximum concurrency ≥ 1.0x` 只是启动通过，不代表真的能塞进一个满长度请求。

```bash
# 构造接近上限的 prompt（英文约 4.95 字符/token），max_tokens 取 4 即可
curl -s -X POST http://<worker-ip>:<port>/v1/chat/completions \
  -H 'Content-Type: application/json' --data-binary @long_req.json \
  | jq -r '.usage.prompt_tokens, .choices[0].finish_reason'
# 实测 260,058 tokens 通过（finish_reason=length），贴住 262144 上限即合格
```

生成长 prompt 的快速写法（约 4.95 字符/token，按目标 token 数反推字符数）：

```python
filler = "The quick brown fox jumps over the lazy dog. This sentence is repeated to fill the context window. "
body = (filler * (target_chars // len(filler) + 1))[:target_chars]   # target_chars ≈ tokens * 4.95
```

## 执行顺序

先用 `--dry-run` 看请求体 → `models update` PUT → `models stop` → `models start` → 看日志确认 KV 容量 → 打长请求验收。

只做前三步很可能撞上 `ValueError`，白等一轮 5 分钟的权重加载和 torch.compile。

## 多模型共存：先算「可声明总量」，再分摊 util

`--gpu-memory-utilization` 是**按整卡总量预约**，不是按剩余量。同一张卡上 N 个模型时，
gpustack 调度器看的是 `allocated`（各模型 claim 之和），一旦超过卡总量就判定「没显存」，
即使 `nvidia-smi` 还显示有几 GiB 空闲。

```
sum(util_i) <= 1.0          # 红线：超过就是超订，新模型调度不进来
claimed_i = util_i * 卡总显存
```

实测（L40 49.14 GiB，三模型共存）：

| 模型 | util | claim |
|---|---|---|
| qwen3.8-27b-l40 | 0.68 | 33.42 GiB |
| whisper-large-v3 | 0.12 | 5.90 GiB |
| qwen3-asr-1.7b | 0.15 | 7.37 GiB |
| **合计** | **0.95** | **46.68 GiB** |

反例：qwen3-asr 最初用 0.35（沿用独占整卡时的配置），三者合计 1.15 → claim 56.51 GiB，
超订 7.37 GiB。**从独占机器搬来的模型一定要重算 util**——那边没有邻居，浪费无所谓。

## 坑：`max_model_len` 默认值会吃掉 KV（ValueError 的第二种成因）

小模型不等于小上下文。qwen3-asr-1.7b 权重只有 3.9 GiB，但 `max_model_len` 默认 **65536**，
vLLM 要求单请求至少 7.0 GiB KV，而 util 0.15 只留出 2.02 GiB：

```
ValueError: To serve at least one request with the model's max seq len (65536),
(7.0 GiB KV cache is needed, which is larger than the available KV cache memory (2.02 GiB).
Based on the available memory, the estimated maximum model length is 18880.
```

**日志最后一句 `estimated maximum model length is N` 就是答案**——要么抬 util，要么把
`--max-model-len` 收到 N 以下。ASR / embedding 这类模型根本不需要 64K 上下文，
直接收窄最划算（qwen3-asr 收到 16384 → 只需 1.75 GiB KV，util 0.15 绰绰有余）。

反推公式（用日志实测值，别猜）：

```
单请求所需 KV  已知：max_len L1 需要 KV1（日志给）
目标 max_len L2 -> 需 KV2 = KV1 * L2 / L1
可达 KV         = util * 卡总量 - 权重实测占用
```

典型收窄幅度：ASR 16384、embedding/reranker 8192、小对话模型 32768。

## 显存的两种控制手段：**先改写参数，改不了才碰 claim**

调度器认的是实例的 `computed_resource_claim.vram`（下称 claim）。claim 有两个来源，
**优先让后端自己算准，不要一上来就手改**：

| 手段 | 适用 | 代价 |
|---|---|---|
| **① 原生参数（首选）** | 后端自己支持显存配额：vLLM/SGLang 的 `--gpu-memory-utilization`、`--kv-cache-memory`；SGLang 的 `--mem-fraction-static` | 改 `backend_parameters` 后**必须 stop+start**（§5.33） |
| **② 手改 claim（兜底）** | 后端没有显存参数（Custom 自建镜像、`--omni` 扩散类模型等），claim 只能按模型文件大小估 | 实例不重建即可生效，但 stop+start 后会**变回估算值**，要重改 |

判断顺序：`models get <模型>` 看 `backend_parameters` 里有没有 util 类参数 →
有就走 ①；没有 / 后端不认（见下方 `--omni` 例外）才走 ②。

### 两类 claim 算法

| 后端 | claim 怎么来 | 能调到多准 |
|---|---|---|
| **vLLM / SGLang** 等内置后端 | `vram_utilization × 卡总显存`，由 `--gpu-memory-utilization` 精确控制 | 精确 |
| **Custom**（自建镜像 + `run_command`） | **gpustack 按模型文件大小估算**，且有 2 GiB 下限 | ❌ 没有 util 参数，只能事后改 claim |
| **扩散 / omni 模型**（`--omni`，如 Z-Image） | **同样按模型文件大小估**，传了 `--gpu-memory-utilization` 也**不影响 claim**，只影响真实占用 | ❌ 只能事后改 claim |

### 共卡时怎么算（`sum(claim) ≤ 卡总显存`）

vLLM 后端 claim = `util × 卡总量`，**两张卡放三个模型时调度器看 claim 之和**，`nvidia-smi` 有空闲也没用。

实测（L4 23.99 GiB，whisper-large-v3 与 whisper-turbo 共卡）：

| 配置 | claim 合计 | 结果 |
|---|---|---|
| turbo util 0.9（21.5）+ whisper util 0.3（7.2） | **28.7 GiB** | ❌ 起不来：`starting` 后被反复重启 |
| turbo util **0.45**（11.6）+ whisper util **0.4**（9.6） | **20.39 GiB** | ✅ 一次通过 |

**共卡第一反应就是调 util，不要改 claim** —— 改 util 的 claim 会自己跟上，而且重启后不会再错。

**为什么估不准**（186 L4，5 个 Custom 音频模型实测）：

| 模型 | 模型文件 | claim | 倍数 | 实际占用 |
|---|---|---|---|---|
| mms-lid-256 | 3.60 GiB | 6.32 GiB | 1.76x | 2.25 GiB |
| omniasr-uyghur | 1.33 GiB | 3.46 GiB | 2.60x | 0.90 GiB |
| nemotron-3-diarization | 0.55 GiB | 2.44 GiB | 4.44x | 0.56 GiB |
| redimnet2-b6 | 0.05 GiB | **2.00 GiB** | 触及 2 GiB 下限 | 0.34 GiB |
| enhancer_stage2 | 0.66 GiB | **2.00 GiB** | 触及 2 GiB 下限 | 0.34 GiB |
| **合计** | 6.19 GiB | **16.22 GiB** | — | **4.39 GiB** |

声明 16.22 GiB，实际只用 4.39 GiB —— **虚占 11.8 GiB**。小模型吃 2 GiB 下限最亏
（redimnet2 文件才 50 MiB，实际 344 MiB，却声明 2 GiB）。

对照 vLLM 侧：L40 上 qwen3.8 `util 0.68 × 47.99 = 32.63 GiB`，与 claim 完全一致，无需额外干预。

### 为什么必须管它：调度器按 claim 拒绝，`nvidia-smi` 有空也不算

超订后新模型会被判定「无可用显存」，即使 `nvidia-smi` 显示还空着几 GiB。
典型案例：L4 声明 16.22/23.99 GiB（只剩 7.77），而 hy-mt2 权重需 7.57 GiB，装不进去；
但真实占用只有 4.87 GiB，物理上完全够。

### ② 手改 claim 的方法（仅在没参数可调时用）

`computed_resource_claim` 是**实例级可写字段**：

```
PUT /v2/model-instances/{id}
{
  "source": "local_path",
  "name": "<实例名>", "model_name": "<模型名>",
  "local_path": "<路径>",                  ← 必带，漏了报 422
  "computed_resource_claim": {
    "is_unified_memory": false,
    "offload_layers": null, "total_layers": null,
    "ram": 2147483648,
    "vram": {"0": <字节数>},                ← key 是 GPU 序号
    "tensor_split": null,
    "vram_utilization": 0.0                 ← Custom 后端恒为 0
  }
}
```

**必带三件套**：`source` / `name` / `model_name`；`source=local_path` 时**还要带 `local_path`**，
否则 422 `local_path must be provided when source is 'local_path'`。

```bash
# 现成写法：读实例 → 改 vram → 原样 PUT 回
info=$(curl -s -b $CK "$BASE/v2/model-instances/$ID")
curl -s -b $CK -X PUT "$BASE/v2/model-instances/$ID" -H 'Content-Type: application/json' \
  -d "{\"source\":\"local_path\",
       \"name\":$(echo "$info" | jq .name),
       \"model_name\":$(echo "$info" | jq .model_name),
       \"local_path\":$(echo "$info" | jq .local_path),
       \"computed_resource_claim\":{\"is_unified_memory\":false,\"offload_layers\":null,
         \"total_layers\":null,\"ram\":2147483648,\"vram\":{\"0\":644245094},
         \"tensor_split\":null,\"vram_utilization\":0.0}}"
```

### 设成多少？

按**实际占用**给，留 20~30% 余量即可，别贴死：

```bash
nvidia-smi -i <idx> --query-compute-apps=pid,used_memory --format=csv
```

实测下调后效果（L4）：

| | 调整前 | 调整后 |
|---|---|---|
| L4 allocated | 16.22 GiB | **5.60 GiB** |
| 5 个实例状态 | running | **running（全程未中断）** |
| 腾出的可声明空间 | — | **10.6 GiB** |

**PUT 只改声明值，不重建 workload**，所以服务不会中断 —— 这点和改 `backend_parameters`
（必须 stop+start）完全不同。

### 注意：改的是「实例」不是「模型」

`computed_resource_claim` 挂在实例上，**模型层没有这个字段**：

- `models get` / `PUT /v2/models/{id}` 里找不到它
- 实例一旦被 stop+start 重建，会按原估算重新算回来 → **需要重新 PUT 一次**
- gpustack 重启后是否保留，取决于它是否重新拉取 worker 上报的 claim，建议重启后核对一次
