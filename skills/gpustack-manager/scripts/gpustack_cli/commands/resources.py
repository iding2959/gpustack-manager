"""资源与健康类命令：health / gpus / clusters / dashboard / usage /
api-keys / backends / benchmarks。

这些命令都是「看」为主，共用同一套列表翻页、表格与单位换算逻辑。
"""

import argparse
import datetime
import json
import sys
from typing import Any, Dict, List

from .. import EXIT_API, EXIT_OK, UsageError, add_sub
from ..config import Config
from ..http import BODY_SNIPPET, _request, fetch_list, get_json, require_ok
from ..output import (
    dump_json,
    format_table,
    human_bytes,
    json_list_payload,
    pct,
    print_table,
    sort_items,
    summarize_probe,
)
from ..resolve import source_label


def cmd_health(cfg: Config, args: argparse.Namespace) -> int:
    probes = (("healthz", "/healthz"), ("readyz", "/readyz"), ("version", "/version"))
    payload: Dict[str, Any] = {}
    rows: List[List[Any]] = []
    failed: List[str] = []
    for name, path in probes:
        response = _request(cfg, "GET", path)
        raw = response.text.strip()
        if response.ok:
            try:
                payload[name] = json.loads(raw) if raw else None
            except ValueError:
                payload[name] = raw
        else:
            payload[name] = {"http_status": response.status, "body": raw[:BODY_SNIPPET]}
            failed.append(name)
        rows.append([name, response.status, summarize_probe(payload[name])])

    if args.json:
        dump_json(payload)
    else:
        print(format_table(["端点", "HTTP", "结果"], rows))
        if not failed:
            print("\n服务正常。")
    if failed:
        print(f"探针失败: {', '.join(failed)}", file=sys.stderr)
        return EXIT_API
    return EXIT_OK


def cmd_gpus_list(cfg: Config, args: argparse.Namespace) -> int:
    payload, items = fetch_list(cfg, "/v2/gpu-devices", params={"cluster_id": args.cluster_id})
    items = sort_items(items)
    if args.json:
        dump_json(json_list_payload(payload, items))
        return EXIT_OK
    rows = []
    for device in items:
        memory = device.get("memory") or {}
        rows.append(
            [
                device.get("worker_name"),
                device.get("index"),
                device.get("name"),
                f"{human_bytes(memory.get('used'))}/{human_bytes(memory.get('total'))}",
                human_bytes(memory.get("allocated")),
                pct(memory.get("utilization_rate")),
            ]
        )
    print_table(["worker", "序号", "型号", "显存 used/total", "已分配", "利用率"], rows)
    if rows:
        print(f"\n共 {len(rows)} 张 GPU。")
    return EXIT_OK


def cmd_clusters_list(cfg: Config, args: argparse.Namespace) -> int:
    payload, items = fetch_list(cfg, "/v2/clusters")
    items = sort_items(items)
    if args.json:
        dump_json(json_list_payload(payload, items))
        return EXIT_OK
    rows = [
        [
            cluster.get("id"),
            cluster.get("name"),
            cluster.get("provider"),
            cluster.get("state"),
            cluster.get("workers"),
            cluster.get("ready_workers"),
            cluster.get("gpus"),
            cluster.get("models"),
            "是" if cluster.get("is_default") else "否",
        ]
        for cluster in items
    ]
    print_table(["ID", "名称", "provider", "状态", "worker", "ready", "GPU", "模型", "默认"], rows)
    if rows:
        print(f"\n共 {len(rows)} 个集群。")
    return EXIT_OK


def cmd_my_models(cfg: Config, args: argparse.Namespace) -> int:
    """/v2/my-models 是「当前 key 能看到/能调用」的模型入口（ModelRoute/ModelAccess）。

    /v2/models 按 principal 归属过滤，多用户实例上用别人的 key 会全空；此时靠这个命令
    与 dashboard 的聚合计数还原真实部署情况。
    """
    payload, items = fetch_list(cfg, "/v2/my-models")
    items = sort_items(items)
    if args.json:
        dump_json(json_list_payload(payload, items))
        return EXIT_OK
    rows = [
        [
            item.get("id"),
            item.get("name"),
            item.get("targets"),
            item.get("ready_targets"),
            item.get("access_policy"),
            item.get("owner_principal_id"),
        ]
        for item in items
    ]
    print_table(["ID", "名称", "targets", "ready", "访问策略", "owner"], rows)
    if rows:
        print(f"\n共 {len(rows)} 个模型入口（ready 是就绪目标数，0 表示目标模型没起来）。")
    return EXIT_OK


def cmd_dashboard(cfg: Config, args: argparse.Namespace) -> int:
    # 多集群实例上不带 cluster_id 会拿到全 0（服务端按「当前集群」算，而当前集群可能不是有负载的那个）
    payload = get_json(cfg, "/v2/dashboard", params={"cluster_id": getattr(args, "cluster_id", None)})
    if args.json:
        dump_json(payload)
        return EXIT_OK
    counts = (payload or {}).get("resource_counts") or {}
    load = ((payload or {}).get("system_load") or {}).get("current") or {}
    print("资源统计")
    print(
        format_table(
            ["资源", "数量"],
            [
                ["集群", counts.get("cluster_count")],
                ["worker", counts.get("worker_count")],
                ["GPU", counts.get("gpu_count")],
                ["模型", counts.get("model_count")],
                ["实例", counts.get("model_instance_count")],
            ],
        )
    )
    print("\n当前负载")
    print(
        format_table(
            ["指标", "当前"],
            [
                ["CPU", pct(load.get("cpu"))],
                ["内存", pct(load.get("ram"))],
                ["GPU", pct(load.get("gpu"))],
                ["显存", pct(load.get("vram"))],
            ],
        )
    )
    return EXIT_OK


def cmd_usage_summary(cfg: Config, args: argparse.Namespace) -> int:
    today = datetime.date.today()
    start_date = args.start_date or (today - datetime.timedelta(days=30)).isoformat()
    end_date = args.end_date or today.isoformat()
    payload = get_json(
        cfg, "/v2/usage/summary", params={"start_date": start_date, "end_date": end_date}
    )
    if args.json:
        dump_json(payload)
        return EXIT_OK
    labels = (
        ("total_tokens", "总 token"),
        ("input_tokens", "输入 token"),
        ("output_tokens", "输出 token"),
        ("token_active_users", "token 活跃用户"),
        ("gpu_hours", "GPU 小时"),
        ("instance_hours", "实例小时"),
        ("storage_gb_days", "存储 GB·天"),
        ("active_users", "活跃用户"),
    )
    data = payload or {}
    rows = [[label, data.get(key)] for key, label in labels]
    print(f"统计区间: {start_date} ~ {end_date}")
    print(format_table(["指标", "值"], rows))
    return EXIT_OK


def cmd_backends_list(cfg: Config, args: argparse.Namespace) -> int:
    payload, items = fetch_list(cfg, "/v2/inference-backends")
    items = sort_items(items)
    if args.json:
        dump_json(json_list_payload(payload, items))
        return EXIT_OK
    rows = [
        [
            item.get("id"),
            item.get("backend_name"),
            item.get("default_version"),
            "是" if item.get("is_built_in") else "否",
            "启用" if item.get("enabled") else "停用",
            item.get("description") or ",".join((item.get("version_configs") or {}).keys()),
        ]
        for item in items
    ]
    print_table(["ID", "后端", "默认版本", "内置", "状态", "描述/版本"], rows)
    if rows:
        print(
            "\n提示：models create --backend 传这里的后端显示名（如 vLLM / SGLang / MindIE / VoxBox）。"
            "\n      新镜像优先加在内置后端的「版本」里（backends add-version），只有非内置引擎才新建后端。"
        )
    return EXIT_OK


# 内置引擎的显示名；其它名字一律视为自定义后端
BUILTIN_BACKENDS = ("vLLM", "SGLang", "MindIE", "VoxBox")


def _version_lists(cfg: Config, path: str) -> tuple:
    """拉当前 OTA 源里内置 runner 目录与 override 条目。

    worker 是按「backend(框架) × service × service_version」去目录里查版本的，
    查不到就把 worker 过滤掉（No suitable workers）。所以加版本必须同步目录。
    """
    registry = get_json(cfg, path)
    content = ((registry or {}).get("custom") or {}).get("content")
    entries: Optional[List[Dict[str, Any]]] = None
    if content:
        try:
            entries = json.loads(content)
        except ValueError:
            entries = None
    return registry or {}, entries


def cmd_backends_versions(cfg: Config, args: argparse.Namespace) -> int:
    target = args.backend
    backends = get_json(cfg, "/v2/inference-backends") or {}
    items = backends.get("items") or []
    backend = next((b for b in items if str(b.get("backend_name")) == target), None)
    if backend is None:
        raise UsageError(f"找不到后端 {target!r}；先 backends list")
    configs = backend.get("version_configs") or {}

    # 目录条目的真身在 /v2/runner-override-entries（OTA 那边是异步刷新的缓存，会落后）
    registry, entries = _version_lists(cfg, "/v2/ota-sources/built-in-backend")
    payload, catalog = fetch_list(cfg, "/v2/runner-override-entries", params={"perPage": 500})
    entries = catalog or entries
    resolvable = set()
    for entry in entries or []:
        # 版本名匹配是跨框架的：vllm/qwen4 配 cuda 或 rocm 镜像都能被接受
        service = (entry.get("service") or "").lower()
        if service == target.lower() or service == target.lower().replace("-custom", ""):
            resolvable.add(entry.get("service_version"))

    rows = []
    for name, conf in sorted(configs.items()):
        conf = conf or {}
        # 目录里登记的是上游版本号（qwen4），后端版本名是带后缀的（qwen4-custom）
        in_catalog = "是" if (name in resolvable or name[: -len("-custom")] in resolvable) else "**否（调度会被过滤）**"
        rows.append(
            [
                name,
                conf.get("image_name"),
                conf.get("entrypoint") or "-",
                "有" if conf.get("run_command") else "无",
                conf.get("custom_framework") or "-",
                in_catalog,
            ]
        )
    if args.json:
        dump_json({"backend": target, "versions": configs, "catalog_entries": len(entries or [])})
        return EXIT_OK
    print_table(["版本", "镜像", "entrypoint", "run_command", "框架", "在 runner 目录"], rows)
    print(
        f"\n共 {len(rows)} 个版本。runner 目录条目 {len(entries or [])} 条"
        f"（来源 {(registry.get('custom') or {}).get('url') or '官方'}）。"
    )
    return EXIT_OK


def cmd_backends_add_version(cfg: Config, args: argparse.Namespace) -> int:
    """给已有后端加版本，并按需把版本补进 runner 目录。

    版本名以 -custom 结尾才被服务端接受（内置后端同样规则）；内置后端的自定义版本
    必须同时存在于 runner 目录，否则调度器直接过滤 worker。
    """
    backend_name = args.backend
    version = args.version
    if not version.endswith("-custom"):
        raise UsageError(f"版本名 {version!r} 必须以 -custom 结尾（服务端硬校验）")
    if not args.image_name:
        raise UsageError("必须给 --image-name")
    if not backend_name.endswith("-custom") and backend_name not in BUILTIN_BACKENDS:
        raise UsageError(f"后端 {backend_name!r} 既不是内置名 {BUILTIN_BACKENDS} 也不是 *-custom")

    backends = get_json(cfg, "/v2/inference-backends") or {}
    items = backends.get("items") or []
    backend = next((b for b in items if str(b.get("backend_name")) == backend_name), None)
    if backend is None:
        raise UsageError(f"找不到后端 {backend_name!r}")

    configs = dict(backend.get("version_configs") or {})
    configs[version] = {
        "image_name": args.image_name,
        "run_command": args.run_command
        or "{{model_path}} --host {{worker_ip}} --port {{port}} --served-model-name {{model_name}}",
        "entrypoint": args.entrypoint or "vllm serve",
        "custom_framework": args.framework or "cuda",
        "env": {},
        "source_name": None,
        "source_type": None,
    }
    body = {
        "backend_name": backend_name,
        "default_version": backend.get("default_version"),
        "default_backend_param": backend.get("default_backend_param") or [],
        "default_run_command": backend.get("default_run_command") or "",
        "default_entrypoint": backend.get("default_entrypoint") or "",
        "description": backend.get("description"),
        "version_configs": configs,
    }
    if args.dry_run:
        dump_json(body)
        return EXIT_OK
    require_ok(_request(cfg, "PUT", f"/v2/inference-backends/{backend.get('id')}", data=body))
    print(f"已给后端 {backend_name} 添加版本 {version} → {args.image_name}")

    if not args.skip_catalog:
        _ensure_catalog_entry(cfg, backend_name, version, args.image_name, args.framework or "cuda")
    print(f"\n下一步：model 用 backend={backend_name} backend_version={version} 部署/重启（image_name 必须为空）")
    return EXIT_OK


def _ensure_catalog_entry(cfg: Config, backend_name: str, version: str, image_name: str, framework: str) -> None:
    """把版本补进 runner 目录的 custom 源（official 会因此被整体替代）。"""
    registry, entries = _version_lists(cfg, "/v2/ota-sources/built-in-backend")
    entries = entries or []
    service = "vllm" if backend_name in ("vLLM",) else backend_name.lower()
    wanted = {
        "backend": framework,
        "backend_version": "13.2",
        "original_backend_version": "13.2.1",
        "backend_variant": "",
        "service": service,
        "service_version": version,
        "platform": "linux/amd64",
        "docker_image": image_name,
        "deprecated": False,
        "dependencies": None,
    }
    merged = [e for e in entries if not (e.get("service") == service and e.get("service_version") == version)]
    merged.append(wanted)
    source = (registry.get("custom") or {}).get("url")
    if not source:
        print(
            "！runner 目录还没有 custom 源，无法自动补版本。\n"
            "  GPUStack 只接受 source_type=url：把合并后的 JSON 放到一个 HTTP 地址，然后\n"
            "  PUT /v2/ota-sources/built-in-backend "
            '{"remote_enabled":true,"official":{"auto_update_hours":12},'
            '"custom":{"source_type":"url","url":"<地址>","auto_update_hours":0}}，再 POST .../reload'
        )
        return
    # custom 源只能给 URL，改不了内容；缺口要人工合并进那个 URL 背后的文件
    print(
        f"！runner 目录（{source}）里还没有 {version}，调度器会把 worker 过滤成 "
        '"does not support backend version"。\n'
        f"  该源只接受 URL，无法由 CLI 改写内容：把下面这条合并进 JSON（共 {len(merged)} 条）后 PUT 回同一地址：\n"
        + json.dumps(wanted, ensure_ascii=False)
    )


def register_health(subparsers: Any, common: argparse.ArgumentParser) -> None:
    """注册 health（必须最先注册，保持 --help 里的顺序）。"""
    p_health = add_sub(subparsers, "health", "健康检查（/healthz /readyz /version）", common)
    p_health.set_defaults(func=cmd_health)


def register(subparsers: Any, common: argparse.ArgumentParser) -> None:
    """注册 gpus/clusters/dashboard/usage/api-keys/benchmarks/backends。"""
    # gpus
    p_gpus = add_sub(subparsers, "gpus", "GPU 设备", common)
    gpus_sub = p_gpus.add_subparsers(dest="action", metavar="<操作>", required=True)
    p = add_sub(gpus_sub, "list", "列出 GPU 设备", common)
    p.add_argument("--cluster-id", type=int, help="按集群过滤")
    p.set_defaults(func=cmd_gpus_list)

    # clusters
    p_clusters = add_sub(subparsers, "clusters", "集群", common)
    clusters_sub = p_clusters.add_subparsers(dest="action", metavar="<操作>", required=True)
    p = add_sub(clusters_sub, "list", "列出集群", common)
    p.set_defaults(func=cmd_clusters_list)

    p = add_sub(subparsers, "my-models", "当前 key 可见的模型入口（/v1 能调用的那一批）", common)
    p.set_defaults(func=cmd_my_models)

    p = add_sub(subparsers, "dashboard", "集群概览（资源统计 + 当前负载）", common)
    p.add_argument("--cluster-id", type=int, help="按集群统计（多集群实例必须给，否则服务端按当前集群返回全 0）")
    p.set_defaults(func=cmd_dashboard)

    # usage
    p_usage = add_sub(subparsers, "usage", "用量统计", common)
    usage_sub = p_usage.add_subparsers(dest="action", metavar="<操作>", required=True)
    p = add_sub(usage_sub, "summary", "用量汇总（服务端要求 start_date/end_date，缺省取最近 30 天）", common)
    p.add_argument("--start-date", dest="start_date", metavar="YYYY-MM-DD", help="起始日期")
    p.add_argument("--end-date", dest="end_date", metavar="YYYY-MM-DD", help="结束日期")
    p.set_defaults(func=cmd_usage_summary)

    # backends
    p_backends = add_sub(subparsers, "backends", "推理后端配置", common)
    backends_sub = p_backends.add_subparsers(dest="action", metavar="<操作>", required=True)
    p = add_sub(backends_sub, "list", "列出推理后端", common)
    p.set_defaults(func=cmd_backends_list)

    p = add_sub(backends_sub, "versions", "看某后端的全部版本及其是否在 runner 目录里", common)
    p.add_argument("backend", help="后端显示名，如 vLLM / vLLM-xxx-custom")
    p.set_defaults(func=cmd_backends_versions)

    p = add_sub(backends_sub, "add-version", "给已有后端加一个版本（版本名必须 *-custom）", common)
    p.add_argument("backend", help="后端显示名；内置引擎直接用它，如 vLLM")
    p.add_argument("version", help="版本名，必须以 -custom 结尾，如 qwen4-custom")
    p.add_argument("--image-name", required=True, help="镜像名")
    p.add_argument("--entrypoint", help="覆盖镜像入口命令，默认 vllm serve")
    p.add_argument("--run-command", help="执行命令模板，默认 {{model_path}} --host {{worker_ip}} --port {{port}} --served-model-name {{model_name}}")
    p.add_argument("--framework", help="框架，默认 cuda（rocm/cann 等）")
    p.add_argument("--skip-catalog", action="store_true", help="不去补 runner 目录（仅当目录里已经有该版本时用）")
    p.add_argument("--dry-run", action="store_true", help="只打印请求体")
    p.set_defaults(func=cmd_backends_add_version)
