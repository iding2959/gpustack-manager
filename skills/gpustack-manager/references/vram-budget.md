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