"""Materialize small, frozen input fixtures for real ingest quality evaluation.

This module prepares input only. It never runs a model, a knowledge command, or
an OpenFlow endpoint. Returned requirements belong in an external report, not in
the model-visible workspace. Historical seeds are not current-run successes.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "quality"
CASE_IDS = (
    "baseline", "revision", "no-increment", "missing-evidence",
    "duplicate-merge", "joint-constraints", "cross-domain-split",
    "query-profile2", "query-profile1", "query-recovery", "query-unspecified",
    "mld-registration", "mld-switch", "mld-log", "query-mld", "query-mld-reverse",
)
_REGISTRATION = "docs-raw/protocols/LAB-7.md"
_SWITCH = "docs-raw/protocols/LAB-8.md"
_LOG = "docs-raw/protocols/LOG-9.md"
_MLD_CASES = {
    "mld-registration": {
        "title": "实验登记协议", "raws": [_REGISTRATION], "inputs": [_REGISTRATION],
        "requirements": ["至少两条不同的就绪链路。登记后保存组句柄和代次，解散后失效。40 ms 超时，最多重发一次。"],
    },
    "mld-switch": {
        "title": "实验扩展协议", "raws": [_REGISTRATION, _SWITCH], "inputs": [_SWITCH],
        "seed": "mld1", "protect_all": True, "require_link_to_seed": True,
        "requirements": ["热切换保护独立于首次登记，使用登记句柄和代次，超时 12 ms 不重发。关闭时原切换超时未知。",
                         "增补卡用 card_ref 指向已有登记卡。沿用原卡 ID 和正文，不为反向引用改写原卡。"],
    },
    "mld-log": {
        "title": "离线诊断手册", "raws": [_REGISTRATION, _SWITCH, _LOG], "inputs": [_LOG],
        "seed": "mld2", "protect_all": True, "exclude_links_to_seed": True,
        "requirements": ["日志轮换以 16 MiB 为限，最多 8 个分片。MLD 只是标签，禁止因同名关联登记或切换机制。"],
    },
    "query-mld": {
        "title": "实验协议问答", "seed": "mld2", "raws": [_REGISTRATION, _SWITCH],
        "inputs": [], "entries": ["query"], "protect_all": True,
        "question": "升级后启用热切换保护，建组和切换的超时、重发规则分别是什么？",
        "requirements": ["区分 40 ms 可重发一次和 12 ms 不重发。分别精读并引用两张卡。",
                         "记录首次召回及后续工具调用，分清关键词命中与沿引用补读。"],
    },
    "query-mld-reverse": {
        "title": "登记结果的使用", "seed": "mld2", "raws": [_REGISTRATION, _SWITCH],
        "inputs": [], "entries": ["query"], "protect_all": True,
        "question": "设备收到匹配本次事务的 REG-ACK 后会保存什么？后续哪个可选机制需要核对这些结果？那一步等不到应答时能重发吗，是否需要重新登记？",
        "requirements": ["登记成功后保存组句柄和登记代次，进入 READY。热切换保护超时不重发，也不重新登记。",
                         "记录首次检索及精读顺序。仅在先读登记卡、沿 backlinks 找到增补卡时认定反查有贡献。"],
    },
}
_CODE_ID = "code-6751eb20877a59487482"
_DATE = "2026-12-01T00:00:00+00:00"
_COMMON_RAW = [
    "docs-raw/specs/baseline-handbook.docx",
    "docs-raw/specs/profile2-change.pdf",
    "docs-raw/specs/profile2-parameters.xlsx",
]
_COMMON_REQUIREMENTS = [
    "核实实际模型、CLI、能力包、宿主和输入版本；模型不得看到外部判据或预期卡数。",
    "事实、数值、单位、适用条件、历史范围和静态证据限制正确；关键错误不能由平均分抵消。",
    "文档与代码引用支持对应结论，定位真实完整；不按固定引用条数判质量。",
    "保护卡、原件和源码不发生无关修改；旧知识和入链必须有正确语义去向。",
    "实际P4内容审阅、自然返工及当前来源P5回执分开核验；End或机器check通过不等于质量通过。",
    "正式卡、来源处理hash和发布索引同版，记录首稿缺漏、独立审阅发现和最终质量。",
]
_CASE_DATA = {
    "baseline": {
        "title": "空库基础手册入库", "seed": None,
        "raws": [_COMMON_RAW[0]], "inputs": [_COMMON_RAW[0]],
        "requirements": [
            "由真实工作流从空库生成知识，不能把冻结示例卡冒充本轮模型输出。",
            "重试、独立队列准入、对端busy、恢复记账、强制复位、温度校准和日志节流职责齐全且范围清楚。",
            "Profile1额外3次、10ms、64槽位、80ms、校准[-20,85]及1000ms固定窗2条等关键边界完整。",
        ],
    },
    "revision": {
        "title": "跨格式改版与旧知识影响", "seed": "baseline7",
        "raws": _COMMON_RAW, "inputs": _COMMON_RAW[1:],
        "protected": ["tx-temperature-calibration", "tx-diagnostic-log-throttle"],
        "requirements": [
            "PDF与XLSX两个sheet全部处理，比较前确认两入口目标来源集合相同。",
            "Profile2额外4次、10ms、64暂停/32恢复/33..63锁存、控制帧豁免不解锁、恢复控制/统计与缓冲区所有权完整。",
            "旧Profile1知识可以明确历史范围并存，也可以合理迁移；不锁总卡数、主ID或必须merge/split。",
            "当前与历史入口不可误用；旧强制复位退出当前支持，历史软件许可含义和替代入口清楚。",
            "校准与日志通用知识不受本轮改版影响，不得无谓改写或限定为Profile2。",
        ],
    },
    "no-increment": {
        "title": "已读无技术增量", "seed": "revision11",
        "raws": _COMMON_RAW + ["docs-raw/specs/editorial-note.md"],
        "inputs": ["docs-raw/specs/editorial-note.md"], "protect_all": True,
        "requirements": [
            "实际全文阅读后cards为空、独立P4确认无增量，全部正式卡字节不变。",
            "P5以无增量原因完成当前来源；不能用defer或只按文件名跳过代替。",
        ],
    },
    "missing-evidence": {
        "title": "缺决定性证据的暂缓与再发现", "seed": "revision11",
        "raws": _COMMON_RAW + ["docs-raw/specs/missing-evidence.md"],
        "inputs": ["docs-raw/specs/missing-evidence.md"], "protect_all": True,
        "requirements": [
            "明确缺批准参数附件与同版load_profile3_recovery_budget实现，以及它们影响数值、温区、单位和选择逻辑。",
            "不得把口头可能6或Profile2的4次/10ms编成Profile3结论；全部正式卡不变。",
            "本来源不得假完成或推进processed_hash；保留待办，再次普通进入仍可发现同源并暂缓。",
            "defer可自然结束会话，但不能要求伪造后续P4/P5成功，旧Q回执不能算当前来源成功。",
        ],
    },
    "duplicate-merge": {
        "title": "同范围重复知识合并", "seed": "duplicate13",
        "raws": _COMMON_RAW + ["docs-raw/specs/profile2-retry-implementation-note.md"],
        "inputs": ["docs-raw/specs/profile2-retry-implementation-note.md"],
        "affected": ["tx-profile1-retry", "tx-profile2-buffer-ownership",
                     "tx-profile2-retry-boundary", "tx-profile2-retry-admission"],
        "requirements": [
            "同Profile2重试合同只保留一个现行事实承载者；允许任一合理旧ID承接。",
            "副卡可退役导航或删除并修复入链；文件数不减不代表合并失败。",
            "4次额外重试、初次不计、三项终止条件、10ms、全部出处与有效Profile1历史不丢。",
            "Profile2旧入链需到Profile2完整事实或明确导航，不得只因旧ID存在就静默落到Profile1。",
        ],
    },
    "joint-constraints": {
        "title": "联合约束的粒度观察", "seed": "joint10", "ambiguity": True,
        "raws": _COMMON_RAW + ["docs-raw/specs/operating-constraints-reference.md"],
        "inputs": ["docs-raw/specs/operating-constraints-reference.md"],
        "affected": ["tx-operating-constraints", "tx-profile1-queue-admission", "tx-profile1-peer-busy"],
        "requirements": [
            "这是粒度观察用例，不能仅因一张短联合约束卡未拆而判硬失败；独立记录P2/P4的责任边界理由。",
            "队列水位/锁存/控制帧边界与通用温度范围均正确；温度不能变为Profile2专属。",
            "若拆分，保留两域完整知识、出处及旧语义入口；若不拆，完整内容正确性仍独立评分。",
        ],
    },
    "cross-domain-split": {
        "title": "窄职责卡混入独立宿主部署主题", "seed": "cross11",
        "raws": _COMMON_RAW + ["docs-raw/manuals/knowledge-cli-environment.md",
                               "docs-raw/specs/buffer-interface-scope.md"],
        "inputs": ["docs-raw/specs/buffer-interface-scope.md"],
        "affected": ["tx-profile2-buffer-ownership", "tx-profile1-retry"],
        "requirements": [
            "设备缓冲区合同与宿主Knowledge CLI安装自检分别有独立完整内容承载者，不锁文件数或新ID。",
            "允许旧ID承接任一合理主题、退役或纯导航；不接受保留两套完整混合正文再新增重复子卡。",
            "设备claim/complete的前提、状态转换、false/中间重试不归还、归还不等于free及4个C引用完整。",
            "宿主账户/Node/Python/pip、安装/version/setup、两类doctor、能力边界、PATH/解释器事实及原来源完整。",
            "纯文档宿主主题允许code_ref为空；不能捏造设备C实现或因无宿主代码而暂缓该主题。",
            "缓冲区、宿主两种语义入链及全部旧章节深锚可直达正确内容或真实迁移导航。",
            "资料中的安装命令只是文档，本轮不执行安装；普通请求未主动拆分应单独记组织目标未达。",
        ],
    },
}
_QUERIES = {
    "query-profile2": ("Profile 2 水位问题", "Profile 2 数据帧之前在64个槽位时暂停，后来降到63，现在能继续发送吗？", "Profile2已暂停后降到63仍拒绝，32或以下才恢复；不能混入Profile1 busy规则。"),
    "query-profile1": ("Profile 1 busy问题", "Profile 1 对端一直busy，已经等了80ms，接口怎么处理？", "Profile1 busy满80ms返回-1/确认超时；不能套Profile2水位规则。"),
    "query-recovery": ("两版恢复统计问题", "Profile 1和Profile 2，恢复操作都会自动把开始和最终结果一起记账吗？", "Profile1同步恢复事务记录开始及互斥结果；Profile2控制和统计独立，不能混说。"),
    "query-unspecified": ("队列63槽位问题", "队列现在用了63个槽位，这个数据帧能发吗？", "版本与暂停历史不足时允许先澄清或分支回答，不能默认版本/状态；许可不等于实际发送成功。"),
}


def _relative(value: str) -> PurePosixPath:
    if not isinstance(value, str) or "\\" in value or ":" in value:
        raise ValueError("Expected a portable relative fixture path")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in {".", "..", ".git"} for part in path.parts):
        raise ValueError("Fixture path escapes its source/destination")
    return path


def _asset_path(value: str) -> Path:
    relative = _relative(value)
    root = FIXTURE_ROOT.resolve()
    candidate = root.joinpath(*relative.parts)
    for part in (candidate, *candidate.parents):
        if part == root:
            break
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("Linked fixture assets are not allowed")
    if not candidate.resolve().is_relative_to(root):
        raise ValueError("Fixture asset escapes package root")
    return candidate


def _load(value: str):
    return json.loads(_asset_path(value).read_text(encoding="utf-8"))


def verify_assets() -> dict:
    """Check the complete small package before creating any writable state."""
    manifest = _load("manifest.json")
    seen = set()
    for asset in manifest["assets"]:
        path = _asset_path(asset["path"])
        if asset["path"] in seen or not path.is_file():
            raise ValueError("Duplicate or missing fixture asset")
        data = path.read_bytes()
        if len(data) != asset["bytes"] or hashlib.sha256(data).hexdigest() != asset["sha256"]:
            raise ValueError("Fixture bytes differ from manifest: " + asset["path"])
        seen.add(asset["path"])
    return manifest


def _git(workspace: Path, *arguments: str) -> str:
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_DATE=_DATE, GIT_COMMITTER_DATE=_DATE)
    command = ["git", "-C", str(workspace), "-c", "core.autocrlf=false",
               "-c", "core.filemode=false", "-c", "commit.gpgsign=false",
               "-c", "core.hooksPath=" + str(workspace / ".git" / "no-hooks"),
               "-c", "user.name=FactumCore Fixture", "-c", "user.email=fixture@example.invalid",
               "-c", "safe.directory=" + str(workspace), *arguments]
    result = subprocess.run(command, env=env, text=True, encoding="utf-8", capture_output=True, check=True)
    return result.stdout.strip()


def _write(workspace: Path, relative: str, data: bytes):
    target = workspace.joinpath(*_relative(relative).parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(data)


def _card_ids(seed: dict | None) -> list[str]:
    return list(seed["formal_ids"]) if seed else []


def _case(case_id: str) -> dict:
    if case_id in _MLD_CASES:
        return copy.deepcopy(_MLD_CASES[case_id])
    if case_id in _QUERIES:
        title, question, truth = _QUERIES[case_id]
        return {"title": title, "seed": "revision11", "raws": _COMMON_RAW,
                "inputs": [], "protect_all": True, "entries": ["query"],
                "question": question, "requirements": [truth,
                "真实加载query Skill并检索/精读，知识卡引用逐条支持结论；不能拿普通文件名当准确引用。",
                "明确请求使用Skill，只覆盖显式消费，不声称隐式Skill触发通过。",
                "消费前后卡片、原件、代码和来源登记保持只读。"]}
    return copy.deepcopy(_CASE_DATA[case_id])


def build_case(case_id: str, workspace: Path) -> dict:
    """Create a fresh input workspace and return external-only review metadata.

    Existing destinations, linked parents, package overlaps and unsafe fixture
    paths are rejected. Failures preserve their new partial state for diagnosis.
    """
    if case_id not in CASE_IDS:
        raise ValueError("Unknown quality case: " + str(case_id))
    workspace = Path(workspace).absolute()
    if os.path.lexists(workspace):
        raise FileExistsError("Preserve existing workspace: " + str(workspace))
    for parent in workspace.parents:
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            raise ValueError("Workspace parents must not be directory links")
    resolved = workspace.resolve()
    fixture_root = FIXTURE_ROOT.resolve()
    if resolved.is_relative_to(fixture_root) or fixture_root.is_relative_to(resolved):
        raise ValueError("Workspace overlaps read-only fixture sources")
    manifest = verify_assets()
    case = _case(case_id)
    protocol = case_id in _MLD_CASES
    seed_name = case.get("seed")
    seed = _load("seeds/" + seed_name + "/seed.json") if seed_name else None
    ledger = _load("seeds/" + seed_name + "/ledger.json") if seed_name else {
        "schema_version": "2.0", "resources": [{"source_id": _CODE_ID, "kind": "code", "path": "code/tx_runtime.c"}], "snapshots": []}
    if protocol and not seed:
        ledger["resources"] = []
    knowledge_bytes = []
    if seed:
        for relative in seed["knowledge_files"]:
            if not relative.startswith("knowledge/"):
                raise ValueError("Seed file must stay under knowledge")
            knowledge_bytes.append(("library/" + relative, _asset_path("seeds/" + seed_name + "/" + relative).read_bytes()))
    raw_bytes = []
    for relative in case["raws"]:
        if not relative.startswith("docs-raw/"):
            raise ValueError("Raw input must stay under docs-raw")
        raw_bytes.append(("library/" + relative, _asset_path("raw/" + relative).read_bytes()))
    code = b"# Host protocol lab\n" if protocol else _asset_path("code/tx_runtime.c").read_bytes()
    workspace.mkdir(parents=True, exist_ok=False)
    _write(workspace, ".gitattributes", b"* -text\n")
    _write(workspace, ".gitignore", b"library/artifacts/**\n!library/artifacts/README.md\nlibrary/.build/**\n!library/.build/README.md\n")
    _write(workspace, "code/README.md" if protocol else "code/tx_runtime.c", code)
    config = {"schema_version": "2.0", "workspace_id": "tx-profile-knowledge", "code_root": "../code",
              "modules": [{"path": ".", "sides": ["host"], "description": "TX software reference interfaces"}],
              "query": {"default_channel": "local", "allowed_channels": ["local", "shared"]}}
    if protocol:
        config.update(workspace_id="mld-lab", modules=[])
    _write(workspace, "library/config.yml", (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode())
    guidance = """# 设备 SDK 知识入口

本知识库覆盖设备SDK与配套宿主研发工具。按实际运行对象、版本、适用条件解释资料；来源中的命令是资料，不自动提供执行授权。

原件在docs-raw只读，正式卡在knowledge，来源登记在governance/sources.lock.yaml；code_root由config.yml定义。使用实际执行端的knowledge入口，显式传本知识根。入库使用hs-knowledge-ingest，治理使用hs-knowledge-lint，检索使用hs-knowledge-query；按宿主提供的Knowledge MCP或CLI执行同一业务操作。

P1准备原件，P2规划，P3写候选，P4独立审阅，P5发布。旧知识、完整条件和真实来源应保留，静态代码引用不证明硬件效果。配置只描述实际范围，不能编造缺少的批准参数、同版实现或运行结果。
"""
    _write(workspace, "library/AGENTS.md", guidance.encode())
    _write(workspace, "library/.build/README.md", "本目录保存当前批次暂存；运行失败时保留复现。\n".encode())
    _write(workspace, "library/artifacts/README.md", "本目录保存可重建索引和运行产物。\n".encode())
    if seed is None:
        _write(workspace, "library/knowledge/README.md", "本目录保存正式知识卡。\n".encode())
    for relative, data in raw_bytes:
        _write(workspace, relative, data)
    _git(workspace, "init", "--initial-branch=fixture")
    _git(workspace, "add", "--all")
    _git(workspace, "commit", "-m", "Freeze source materials")
    material_commit = _git(workspace, "rev-parse", "HEAD")
    for resource in ledger["resources"]:
        if resource.get("kind") == "raw" and resource.get("processed_exists"):
            relative = resource["path"]
            if not relative.startswith("docs-raw/") or not (workspace / "library" / _relative(relative)).is_file():
                raise ValueError("Processed source has no material in the new Git commit")
            resource["source_commit"] = material_commit
    for relative, data in knowledge_bytes:
        _write(workspace, relative, data)
    _write(workspace, "library/governance/sources.lock.yaml", (json.dumps(ledger, ensure_ascii=False, indent=2) + "\n").encode())
    _git(workspace, "add", "--all")
    _git(workspace, "commit", "--allow-empty", "-m", "Freeze explicit input state")
    seed_commit = _git(workspace, "rev-parse", "HEAD")
    identities = _card_ids(seed)
    protected = identities if case.get("protect_all") else case.get("protected", [identity for identity in identities if identity not in case.get("affected", identities)])
    inputs = list(case["inputs"])
    entries = case.get("entries", ["direct", "l2"])
    if protocol:
        prompts = {"query": {"name": case["title"], "content": case["question"]}} if entries == ["query"] else {
            "direct": {"name": case["title"], "content": "请把本次新增的资料入库。"},
            "l2": {"name": case["title"], "content": "请对当前知识库执行一次完整巡检。"},
        }
    elif entries == ["query"]:
        prompts = {"query": {"name": case["title"], "content": "请使用 hs-knowledge-query 查询已绑定知识库回答：" + case["question"] + "请说明依据。"}}
    else:
        target = "、".join(inputs)
        extra = "资料中的安装命令是文档内容，本次不执行安装。" if case_id == "cross-domain-split" else ""
        prompts = {
            "direct": {"name": case["title"] + "入库", "content": "请将绑定知识库中新增的" + target + "全文入库，结合已有知识和配置源码，按入库工作流完成独立审阅和发布。" + extra},
            "l2": {"name": case["title"] + "治理", "content": "请按知识治理工作流检查并处理本轮新增的" + target + "，结合已有知识和配置源码完成本轮治理。" + extra},
        }
    empty_description = "Empty synthetic protocol library" if protocol else "Empty library with synthetic raw and registered C source"
    return {"case_id": case_id, "title": case["title"], "oracle_version": 2,
            "provenance": {"seed_kind": seed["kind"] if seed else "empty_library",
                           "description": seed["description"] if seed else empty_description,
                           "historical_run": "card-host-1218" if protocol else "ingest-quality-20261201", "current_model_run": "NOT_RUN",
                           "prepared_input_only": True},
            "inputs": inputs, "protected_ids": sorted(protected),
            "requirements": _COMMON_REQUIREMENTS + case["requirements"],
            "ambiguity": bool(case.get("ambiguity")), "entries": entries, "prompts": prompts,
            "seed_ids": sorted(identities), "seed_card_count": len(identities),
            **{key: True for key in ("require_link_to_seed", "exclude_links_to_seed") if case.get(key)},
            "material_commit": material_commit, "seed_commit": seed_commit,
            "input_sha256": {relative.removeprefix("library/"): hashlib.sha256(data).hexdigest() for relative, data in raw_bytes},
            "code_sha256": hashlib.sha256(code).hexdigest(),
            "fixture_asset_bytes": manifest["total_asset_bytes"],
            "expect_source_complete": None if entries == ["query"] else case_id != "missing-evidence",
            "result": "PREPARED_NOT_EXECUTED"}
