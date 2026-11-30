# Task playbooks

**When to read**: before running a complete operational sequence — deploy, change parameters, troubleshoot,
expose a model to `/v1`, roll back, label workers, or issue API keys. Commands are copy-paste ready and every
"verified" note is a measured result.

`SKILL.md` keeps only *what the commands are* and *how to judge outcomes*; the step-by-step sequences live here.

---
## 4.1 Deploy a HuggingFace model

```bash
# 1) Discover the cluster id and available backend versions
python3 ../gpustack-manager/scripts/gpustack.py --json clusters list | jq -r '.items[] | "\(.id)\t\(.name)\tdefault=\(.is_default)"'
python3 ../gpustack-manager/scripts/gpustack.py --json backends list | jq -r '.items[] | "\(.backend_name)\tdefault=\(.default_version)"'

# 2) Dry-run first, then drop --dry-run (cluster_id is auto-resolved)
python3 ../gpustack-manager/scripts/gpustack.py models create --dry-run \
  --name qwen3-8b --source huggingface --hf-repo-id Qwen/Qwen3-8B \
  --backend vLLM --replicas 1 --gpu-selector '{"gpus_per_replica": 1}' \
  --backend-parameter "--max-model-len 8192"

# 3) Poll instances until running (pending → scheduled → downloading → starting → running; see 4.3)

# 4) Create a model route, then smoke test (no route = invisible on /v1, see 4.6)
python3 ../gpustack-manager/scripts/gpustack.py routes create --name qwen3-8b --model qwen3-8b
python3 ../gpustack-manager/scripts/gpustack.py --timeout 120 chat --model qwen3-8b --prompt "1+1=?" --max-tokens 32
```

During `downloading`, `download_progress` can read 100 while `state` stays `downloading` (state-machine lag); in `starting`, large models take 3–10 minutes to load weights — both are normal. For `local_path`, swap `--hf-repo-id` for `--local-path` (a path visible inside the worker container) and always pass `--gpu-selector`, otherwise placement is purely memory-claim driven and unstable.

## 4.2 Scale / stop / resume

```bash
python3 ../gpustack-manager/scripts/gpustack.py models scale qwen3-8b -r 2    # scale out
python3 ../gpustack-manager/scripts/gpustack.py models stop qwen3-8b          # replicas=0, instances reclaimed, ports freed
python3 ../gpustack-manager/scripts/gpustack.py models start qwen3-8b -r 1    # NEW instance id
python3 ../gpustack-manager/scripts/gpustack.py --json models list | jq -r '.items[] | "\(.name)\t\(.ready_replicas)/\(.replicas)"'

# Change backend parameters (inspect current params/env/gpu_selector first)
python3 ../gpustack-manager/scripts/gpustack.py models get <model>
python3 ../gpustack-manager/scripts/gpustack.py models update <model> \
  --backend-parameter "--max-model-len 262144" \
  --backend-parameter "--gpu-memory-utilization 0.68" --dry-run
python3 ../gpustack-manager/scripts/gpustack.py models stop  <model>   # PUT never rebuilds: stop+start is required
python3 ../gpustack-manager/scripts/gpustack.py models start <model> -r 1
```

**`PUT /v2/models/{id}` only updates the database record — running instances keep the old args** `[verified]`.
`models get` shows the new values immediately while the instance log still prints the old `non-default args`,
which is easy to misread as "the change did not apply". `--backend-parameter ""` clears the field explicitly.

To use as little VRAM as possible while still serving a single N-token request, vLLM's own `ValueError`
reports both bounds (KV needed per request, fixed overhead); the floor is
`(overhead + per-request KV) / total VRAM`. Measured on an L40 running a 27B NVFP4 model: util 0.9 used
43044 MiB, util **0.68** used **32058 MiB** and still served a 260,058-token request.
Full formula, comparison table and long-request verification live in `../gpustack-manager/references/vram-budget.md`.

## 4.3 Instance log troubleshooting

```bash
# Locate by model name — ids change across stop/start
python3 ../gpustack-manager/scripts/gpustack.py --json instances list --model qwen3-8b \
  | jq -r '.items[] | "\(.id)\t\(.state)\t\(.worker_name)\t\(.port)"'
python3 ../gpustack-manager/scripts/gpustack.py instances logs 3 | tail -n 200   # --tail counts blocks, not lines
python3 ../gpustack-manager/scripts/gpustack.py instances logs 3 --follow        # Ctrl-C to exit
```

Triage: `pending` → read `state_message` (`No suitable workers` / `Matched 0/1 workers by READY status`) — scheduling, not the model. `scheduled` but no container → worker missing `docker.sock` (Pitfall 3). `starting` for >10 min → check the log for weight loading/compilation. `running` but `/v1` errors → verify the model name and hit the instance directly.

## 4.4 Worker maintenance

```bash
python3 ../gpustack-manager/scripts/gpustack.py workers maintenance 1 --enable --message "driver upgrade"
python3 ../gpustack-manager/scripts/gpustack.py workers maintenance 1 --disable
python3 ../gpustack-manager/scripts/gpustack.py --json workers list | jq -r '.items[] | "\(.name)\t\(.state)\tmaintenance=\(.maintenance.enabled)"'
```

**Production-impacting**: the node stops accepting new instances and its running inference is interrupted. Check `instances list` for blast radius and get human confirmation. `--message` records the reason.

## 4.5 Smoke tests

```bash
python3 ../gpustack-manager/scripts/gpustack.py chat --model qwen3-8b --prompt "Who are you in one sentence" --max-tokens 64
python3 ../gpustack-manager/scripts/gpustack.py --json chat --model qwen3-8b --prompt "hi" | jq -r '.choices[0].message.content'
python3 ../gpustack-manager/scripts/gpustack.py chat --model qwen3-8b --prompt "write 3 lines" --stream
python3 ../gpustack-manager/scripts/gpustack.py --json embeddings --model bge-m3 --input "hello" | jq '.data[0].embedding | length'
```

`/v1/models` and `/v2/models` are **different sources**, and `/v1` only exposes a model that has a **model route**. Verified: with the model `1/1 ready` and its instance `running`, `/v1/models` still returned `{"data":[],"object":"list"}` and chat failed with `HTTP 404: {"error":{"message":"Model not found","code":404,"type":"NotFound"}}`. Check the instance state, then the route (see 4.6) — do not blame the model name.

## 4.6 Expose a model to `/v1` (model route)

Without a route the model is invisible to `/v1`: **ready ≠ inferable**. Full chain:

```bash
# 1) Wait for ready: ready_replicas catches replicas, instance is running
python3 ../gpustack-manager/scripts/gpustack.py --json models list | jq -r '.items[] | "\(.name)\t\(.ready_replicas)/\(.replicas)"'
python3 ../gpustack-manager/scripts/gpustack.py --json instances list --model qwen3-8b | jq -r '.items[] | "\(.id)\t\(.state)"'

# 2) Create the route (dry-run first), then verify targets + visibility on /v1
python3 ../gpustack-manager/scripts/gpustack.py routes create --dry-run --name qwen3-8b --model qwen3-8b --weight 1
python3 ../gpustack-manager/scripts/gpustack.py routes create --name qwen3-8b --model qwen3-8b --weight 1
python3 ../gpustack-manager/scripts/gpustack.py routes get qwen3-8b      # targets / ready_targets
curl -s -H "Authorization: Bearer $GPUSTACK_API_KEY" "$GPUSTACK_BASE_URL/v1/models" | jq -r '.data[].id'

# 3) Smoke test; deleting the route removes it from /v1 immediately
python3 ../gpustack-manager/scripts/gpustack.py --timeout 120 chat --model qwen3-8b --prompt "1+1=?" --max-tokens 32
python3 ../gpustack-manager/scripts/gpustack.py routes delete qwen3-8b --yes
```

Verified 2026-10-23 on `qwen35-9b-local`: before the route `/v1/models` was empty and chat 404'd; after `POST /v2/model-routes {"name":"qwen35-9b-local","targets":[{"model_id":2,"weight":1}]}` the model appeared immediately and chat returned `tokens: prompt=17 completion=100 total=117`. Route fields: `name` / `targets` / `ready_targets` / `access_policy`; `ready_targets=0` means the target model is not ready.

**`categories` decides which UI section a model appears in, and auto-inference gets it wrong often**
(ASR / language-ID / diarization models get written as `llm`, so they show up under chat and are missing
from the speech section). A model can be visible in `/v1/models` yet absent from the chat page — that is
almost always this field. See the "categories" section in
`../gpustack-manager/references/schemas.md` for the valid values and the PUT caveat
(`targets` must be included or the route is emptied).

## 4.7 Full inspection

```bash
for c in clusters list models list instances list workers list gpus list; do echo "== $c"; python3 ../gpustack-manager/scripts/gpustack.py $c; done
python3 ../gpustack-manager/scripts/gpustack.py usage summary --start-date 2026-10-20 --end-date 2026-10-23
python3 ../gpustack-manager/scripts/gpustack.py --json gpus list \
  | jq -r '.items[] | "\(.worker_name)\t\(.index)\t\(.name)\t\((.memory.allocated/1073741824*10|floor)/10)GiB / \((.memory.total/1073741824|floor))GiB"'
```

## 4.8 【v2.3.1】Model revisions, rollback and restart

```bash
# Revision history (perPage defaults to 20) and one revision's full spec (incl. replicas)
python3 ../gpustack-manager/scripts/gpustack.py raw GET /v2/models/1/revisions | jq -r '.items[]|"\(.revision)\t\(.created_at)"'
python3 ../gpustack-manager/scripts/gpustack.py raw GET /v2/models/1/revisions/1 | jq -r '.spec'

# Rollback: preview the diff first (changed=false means no-op), then apply; instances are rebuilt
python3 ../gpustack-manager/scripts/gpustack.py raw POST /v2/models/1/rollback-preview --data '{"target_revision":1}'
python3 ../gpustack-manager/scripts/gpustack.py raw POST /v2/models/1/rollback --data '{"target_revision":1}'

# Restart in place (cheaper than stop+start; a changed spec_digest means the spec changed too)
python3 ../gpustack-manager/scripts/gpustack.py raw POST /v2/models/1/restart
```

**A rollback swaps the whole spec, and `replicas` lives in it** — rolling back to a "3 replicas" revision restores 3 replicas. Always run `rollback-preview` and read `changes` first.

## 4.9 【v2.3.1】Worker labels and cluster topology

```bash
# Existing label keys/values, and one worker's current labels (WorkerPublic gains `labels` in v2.3.1)
python3 ../gpustack-manager/scripts/gpustack.py raw GET /v2/workers/label-options | jq -r '.[]|"\(.key)\t\(.values|join(","))"'
python3 ../gpustack-manager/scripts/gpustack.py raw GET /v2/workers/8 | jq -r '.labels'

# Bulk label update
python3 ../gpustack-manager/scripts/gpustack.py raw POST /v2/workers/labels \
  --data '{"worker_ids":[8],"labels":{"topology.gpustack.ai/accelerator-domain":"nvlink-0"}}'

# Topology returns a VOCABULARY, not instance data; unclassified_workers>0 means topology-aware scheduling skips them
python3 ../gpustack-manager/scripts/gpustack.py raw GET /v2/clusters/1/topology \
  | jq -r '.vocabulary.known_keys[].key, .total_workers, .unclassified_workers'
```

Default labels are only `os`/`arch`/`worker-name`. Common topology keys: `topology.gpustack.ai/accelerator-domain` (NVLink/HCCS/UB domain, filled in by hand), `nvidia.com/gpu.clique` (written by the driver).

## 4.10 Check registered model files before deploying

**`models list` only lists model *definitions*, not what is on disk.** The authoritative source for
"can I deploy this path as-is" is `model-files` — despite the name ("download tasks") it is the
**model-file registry**, and `local_path` deployments depend on it.

```bash
# All registered files: path / state / size / bound worker
python3 ../gpustack-manager/scripts/gpustack.py --json model-files list \
  | jq -r '.items[] | [.id, .source, .local_path, .state, ((.size//0)/1073741824|floor|tostring)+"GiB"] | @tsv'

# One file in detail: resolved_paths is the container-visible path, worker_id decides where it can run
python3 ../gpustack-manager/scripts/gpustack.py --json model-files get <id>
```

| `state` | Meaning | Deployable |
|---|---|---|
| `ready` | Files present, `size` filled in | ✅ `models create --local-path <local_path>` |
| `downloading` | Still downloading (`download_progress` may read 100 while lagging) | ⏳ wait |
| `error` | Missing path / failed download — read `state_message` | ❌ fix the files first |

**Do not ignore `worker_id`**: registration is keyed by `(local_path, worker_id)`, so one `ready`
row only proves **that one** worker can see the files; deploying the same path elsewhere still sticks in `scheduled`.

## 5. Pitfalls
