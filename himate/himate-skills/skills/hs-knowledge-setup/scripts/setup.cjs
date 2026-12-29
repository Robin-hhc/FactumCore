#!/usr/bin/env node
"use strict";

const { spawnSync } = require("node:child_process");
const { createHash, randomUUID } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const CLI = "@himate/knowledge-cli";
const MCP = "@himate/knowledge-mcp";
const MCP_OWNER = "himate-knowledge-tools";

// BEGIN GENERATED KNOWLEDGE INSTALLATION POLICY
// Source: @himate/knowledge-mcp/installation-policy; regenerate with dev/sync_knowledge_installation_policy.cjs.
function createInstallationPolicy() {
  const packageName = '@himate/knowledge-mcp';
  const entryName = 'bin/knowledge-mcp.js';
  const requiredFeatures = Object.freeze({ managedUpdates: 1, requestBudgets: 1 });
  const stableVersion = value => typeof value === 'string'
    && /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/u.test(value)
    && value.split('.').every(part => Number.isSafeInteger(Number(part)));
  const compareVersions = (left, right) => {
    if (!stableVersion(left) || !stableVersion(right)) throw new Error('Expected stable tool versions');
    const a = left.split('.').map(Number), b = right.split('.').map(Number);
    for (let index = 0; index < 3; index++) if (a[index] !== b[index]) return a[index] < b[index] ? -1 : 1;
    return 0;
  };
  const metadata = candidate => candidate?.packageJson || candidate?.pkg;
  const supportsContract = (pkg, contract = 'knowledge/1') => !pkg?.knowledgeCompatibility
    || pkg.knowledgeCompatibility.contract === contract;
  const cliRange = pkg => {
    const declared = pkg?.knowledgeCompatibility?.cli?.range;
    if (declared === undefined) return null;
    const match = /^>=(\d+\.\d+\.\d+)\s+<(\d+\.\d+\.\d+)$/u.exec(declared);
    return match && match.slice(1).every(stableVersion) && compareVersions(match[1], match[2]) < 0
      ? { minimum: match[1], maximum: match[2] } : false;
  };
  const supportsCli = (pkg, version) => {
    const range = cliRange(pkg);
    return range !== false && (!range || !stableVersion(version)
      || compareVersions(version, range.minimum) >= 0 && compareVersions(version, range.maximum) < 0);
  };
  const requirementsMet = (pkg, requiredFeatures = {}) => Object.entries(requiredFeatures).every(([name, value]) =>
    Number.isInteger(value) && value >= 1 && Number.isInteger(pkg?.knowledgeCompatibility?.[name])
      && pkg.knowledgeCompatibility[name] >= value);
  const eligible = (candidate, options) => Boolean(candidate && stableVersion(candidate.version || metadata(candidate)?.version)
    && pairedRelease(metadata(candidate), options)
    && supportsCli(metadata(candidate), options.cliVersion)
  );
  const newer = (managed, baseline) => !baseline || managed
    && compareVersions(managed.version || metadata(managed).version, baseline.version || metadata(baseline).version) >= 0
    ? managed : baseline;
  const optionsFor = options => ({ contract: 'knowledge/1', requiredFeatures, ...options });
  const needsPathCandidate = (managed, options = {}) => !eligible(managed, optionsFor(options));
  const select = ({ managed, baseline, ...input } = {}) => {
    const options = optionsFor(input);
    const compatibleManaged = eligible(managed, options) ? managed : null;
    const compatibleBaseline = eligible(baseline, options) ? baseline : null;
    let selected = newer(compatibleManaged, compatibleBaseline);
    const diagnostic = candidate => candidate && stableVersion(candidate.version || metadata(candidate)?.version)
      && supportsContract(metadata(candidate), options.contract) ? candidate : null;
    if (!selected) selected = newer(diagnostic(managed), diagnostic(baseline));
    const source = selected ? selected === managed ? 'managed' : selected.source || 'baseline' : null;
    return { selected: selected || null, source,
      compatible: Boolean(selected && stableVersion(options.cliVersion) && eligible(selected, options)),
      requirementsMet: Boolean(selected && requirementsMet(metadata(selected), options.requiredFeatures)),
      installed: [managed, baseline].filter(Boolean).map(candidate => ({
        version: candidate.version || metadata(candidate)?.version, entry: candidate.entry,
        source: candidate === managed ? 'managed' : candidate.source || 'baseline',
        compatible: Boolean(stableVersion(options.cliVersion) && eligible(candidate, options)),
        requirementsMet: requirementsMet(metadata(candidate), options.requiredFeatures)
      })) };
  };
  const pairedRelease = (pkg, options = {}) => {
    const required = optionsFor(options);
    const policy = pkg?.knowledgeCompatibility, range = cliRange(pkg);
    if (pkg?.name !== packageName || pkg.bin?.['knowledge-mcp'] !== entryName || !stableVersion(pkg.version)
      || policy?.contract !== required.contract || !requirementsMet(pkg, required.requiredFeatures)
      || !stableVersion(policy?.cli?.version) || !range || !supportsCli(pkg, policy.cli.version)) return null;
    return policy;
  };
  return { requiredFeatures, stableVersion, compareVersions, supportsContract, supportsCli, requirementsMet,
    needsPathCandidate, select, pairedRelease };
}
const installationPolicy = createInstallationPolicy();
// END GENERATED KNOWLEDGE INSTALLATION POLICY

// BEGIN GENERATED KNOWLEDGE CLI LOCATOR
// Source: @himate/knowledge-mcp/src/managed-cli.cjs; regenerate with dev/sync_knowledge_installation_policy.cjs.
function findManagedCli(toolRoot, knowledgeRoot) {
  const fs = require('node:fs');
  const path = require('node:path');
  const { createHash } = require('node:crypto');
  const packageName = '@himate/knowledge-cli';
  const launcher = 'distribution/npm/knowledge.js';
  const marker = path.join(toolRoot, '.install.json');
  const reject = (message = 'Managed Knowledge CLI installation could not be verified. Check the npm installation.') => {
    throw Object.assign(new Error(message), { code: 'KNOWLEDGE_INSTALL_UNVERIFIED' });
  };
  const inside = (parent, candidate) => {
    const relative = path.relative(parent, candidate);
    return relative === '' || (!path.isAbsolute(relative) && relative !== '..' && !relative.startsWith('..' + path.sep));
  };
  const outsideLibrary = candidate => {
    if (knowledgeRoot && inside(knowledgeRoot, candidate)) reject('CLI installation entries must be outside the knowledge root.');
    return candidate;
  };
  const evidence = (filename, parent) => {
    if (!fs.lstatSync(filename, { throwIfNoEntry: false })?.isFile()) reject();
    const actual = outsideLibrary(fs.realpathSync(filename));
    if (!inside(parent, actual)) reject();
    return fs.readFileSync(actual);
  };

  try {
    if (!fs.lstatSync(marker, { throwIfNoEntry: false })) return null;
    const canonicalToolRoot = outsideLibrary(fs.realpathSync(outsideLibrary(toolRoot)));
    const markerBytes = evidence(marker, canonicalToolRoot);
    const { package: owner, version, packageRoot, launcherSha256 } = JSON.parse(markerBytes);
    if (owner !== packageName || typeof version !== 'string' || !version
        || typeof packageRoot !== 'string' || !path.isAbsolute(packageRoot)
        || path.basename(packageRoot) !== 'knowledge-cli' || path.basename(path.dirname(packageRoot)) !== '@himate'
        || path.basename(path.dirname(path.dirname(packageRoot))) !== 'node_modules') reject();
    const canonicalPackageRoot = outsideLibrary(fs.realpathSync(outsideLibrary(packageRoot)));
    const metadata = JSON.parse(evidence(path.join(canonicalPackageRoot, 'package.json'), canonicalPackageRoot));
    const runtime = JSON.parse(evidence(path.join(canonicalToolRoot, 'runtime', 'manifest.json'), canonicalToolRoot));
    if (metadata?.name !== packageName || metadata.version !== version || metadata.bin?.knowledge !== launcher
        || runtime?.version !== version || !fs.lstatSync(path.join(canonicalToolRoot, 'knowledge.py'), { throwIfNoEntry: false })?.isFile()) reject();
    const dispatcher = path.join(canonicalPackageRoot, launcher);
    if (createHash('sha256').update(evidence(dispatcher, canonicalPackageRoot)).digest('hex') !== launcherSha256
        || !markerBytes.equals(evidence(marker, canonicalToolRoot))) reject();
    return { argv: [process.execPath, dispatcher], version, tool_root: toolRoot };
  } catch (error) {
    if (error.code === 'KNOWLEDGE_INSTALL_UNVERIFIED') throw error;
    reject();
  }
}
// END GENERATED KNOWLEDGE CLI LOCATOR
const MODELS = "@himate/knowledge-models";
const DEFAULT_REGISTRY = "http://100.102.196.131:4873";
const WINDOWS = process.platform === "win32";
const CAPABILITIES = new Set(["documents", "ocr", "libreoffice"]);
const DEPENDENCY_GAPS = new Set([
  "DEPENDENCY_UNAVAILABLE", "YAML_PARSER_UNAVAILABLE", "LIBREOFFICE_MISSING",
]);
const REPORTING_GAP = "USAGE_REPORTING_SETUP_REQUIRED";
const MODEL_FILES = [
  "docling-project--docling-layout-heron/config.json",
  "docling-project--docling-layout-heron/preprocessor_config.json",
  "docling-project--docling-layout-heron/model.safetensors",
  "docling-project--docling-models/model_artifacts/tableformer/accurate/tm_config.json",
  "docling-project--docling-models/model_artifacts/tableformer/accurate/tableformer_accurate.safetensors",
  "RapidOcr/PP-OCRv6_det_small.onnx",
  "RapidOcr/PP-OCRv6_rec_small.onnx",
  "RapidOcr/ch_ppocr_mobile_v2.0_cls_mobile.onnx",
];

function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  throw error;
}

function readJson(file) {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (error) {
    if (error.code === "ENOENT" || error instanceof SyntaxError) return null;
    throw error;
  }
}

function ordinaryFile(file) {
  return fs.lstatSync(file, { throwIfNoEntry: false })?.isFile();
}

function ordinaryDirectory(file) {
  return fs.lstatSync(file, { throwIfNoEntry: false })?.isDirectory();
}

function parseArgs(args) {
  const [action] = args;
  const rootIndex = args.indexOf("--knowledge-root");
  const root = rootIndex > 0 ? args[rootIndex + 1] : null;
  const capabilityIndex = args.indexOf("--capability");
  const capability = capabilityIndex > 0 ? args[capabilityIndex + 1] : null;
  const inputIndex = args.indexOf("--input");
  const input = inputIndex > 0 ? args[inputIndex + 1] : null;
  const withMcp = args.indexOf("--with-mcp") > 0;
  const pairIndex = args.indexOf("--target-pair");
  const pairValue = pairIndex > 0 ? args[pairIndex + 1] : null;
  const versions = pairValue?.split(",");
  const target = rootIndex > 0 ? ["--knowledge-root", root] : ["--environment-only"];
  const expected = [action, ...target, ...(capabilityIndex > 0 ? ["--capability", capability] : []),
    ...(inputIndex > 0 ? ["--input", input] : []), ...(withMcp ? ["--with-mcp"] : []),
    ...(pairIndex > 0 ? ["--target-pair", pairValue] : []), "--json"];
  if (!["check", "install"].includes(action) || args.length !== expected.length
      || expected.some((value) => !value || args.filter((arg) => arg === value).length !== 1)
      || (pairIndex > 0 && (!withMcp || versions?.length !== 2 || !versions.every(stableVersion)))
      || (capabilityIndex > 0 && !CAPABILITIES.has(capability))
      || (inputIndex > 0 && (!root || !path.isAbsolute(input || "") || /[\r\n\0]/.test(input)))
      || (rootIndex > 0 && (!path.isAbsolute(root) || /[\r\n\0]/.test(root)))) {
    fail("INVALID_ARGUMENT", "用法：setup.cjs check|install (--knowledge-root <绝对路径> [--input <私有配置绝对路径>] | --environment-only) [--with-mcp [--target-pair CLI版本,MCP版本]] [--capability documents|ocr|libreoffice] --json");
  }
  return { action, root, capability, input, withMcp,
    targetPair: versions && { cli: versions[0], mcp: versions[1] } };
}

function samePath(a, b) {
  if (typeof a !== "string" || !path.isAbsolute(a)) return false;
  return WINDOWS ? path.normalize(a).toLowerCase() === path.normalize(b).toLowerCase() : path.normalize(a) === path.normalize(b);
}

function inside(parent, file) {
  const relative = path.relative(parent, file);
  return !relative || (!path.isAbsolute(relative) && relative !== ".." && !relative.startsWith(".." + path.sep));
}

function windowsShare(file) {
  return WINDOWS && (file.toLowerCase().startsWith("\\\\?\\unc\\") || /^\\\\[^?.]/.test(file));
}

function confirmRoot(root, toolRoot) {
  if (windowsShare(root)) fail("REMOTE_EXECUTION_REQUIRED", "请在已确认的 Linux 对端运行 Setup。");
  if (!ordinaryDirectory(root)) fail("KNOWLEDGE_ROOT_UNAVAILABLE", "指定知识根不是可用的普通目录。");
  const actual = fs.realpathSync.native(root);
  if (windowsShare(actual)) fail("REMOTE_EXECUTION_REQUIRED", "Windows 共享盘需要在已确认的 Linux 对端运行 Setup。");
  if (!ordinaryFile(path.join(actual, "config.yml")) || !ordinaryDirectory(path.join(actual, "docs-raw"))
      || !ordinaryDirectory(path.join(actual, "knowledge"))
      || inside(toolRoot, actual) || inside(actual, toolRoot)) {
    fail("KNOWLEDGE_ROOT_UNAVAILABLE", "请选择含 config.yml、docs-raw 和 knowledge 的独立知识根。");
  }
  return actual;
}

function confirmInput(input) {
  if (windowsShare(input)) fail("REMOTE_EXECUTION_REQUIRED", "请在已确认的 Linux 对端提供私有上报配置并运行 Setup。");
  let actual;
  try {
    if (ordinaryFile(input)) actual = fs.realpathSync.native(input);
  } catch {
    // Keep private configuration content and filesystem exception text local.
  }
  if (!actual) fail("SETUP_INPUT_UNAVAILABLE", "无法读取普通私有配置文件，请确认执行端的文件路径和权限。");
  if (windowsShare(actual)) fail("REMOTE_EXECUTION_REQUIRED", "请在已确认的 Linux 对端提供私有上报配置并运行 Setup。");
  return actual;
}

function pathExecutable(name, search = process.env.PATH) {
  for (const entry of (search || "").split(path.delimiter)) {
    const directory = entry.replace(/^"|"$/g, "");
    if (!path.isAbsolute(directory)) continue;
    const file = path.join(directory, name);
    try {
      if (!fs.statSync(file).isFile()) continue;
      fs.accessSync(file, fs.constants.X_OK);
      return file;
    } catch {
      // The entry contains no executable with this name.
    }
  }
  return null;
}

function npmCommand(find) {
  if (!WINDOWS) {
    const executable = find("npm");
    return executable ? [executable] : null;
  }
  const command = find("npm.cmd");
  if (!command) return null;
  const moduleRoot = path.join(path.dirname(command), "node_modules", "npm");
  const entry = path.join(moduleRoot, "bin", "npm-cli.js");
  // Launch the npm CLI itself so cmd.exe never interprets arguments or paths.
  return ordinaryFile(entry) && readJson(path.join(moduleRoot, "package.json"))?.name === "npm"
    ? [process.execPath, entry] : null;
}

function run(argv, args, timeout = 30000) {
  return spawnSync(argv[0], [...argv.slice(1), ...args], {
    cwd: os.tmpdir(), windowsHide: true, encoding: "utf8", timeout, maxBuffer: 1024 * 1024,
  });
}

function probePython(find, execute, needsPip) {
  // Match the npm launcher's interpreter selection, including its py.exe order.
  const configured = process.env.HIMATE_KNOWLEDGE_PYTHON;
  const candidates = path.isAbsolute(configured || "") ? [[configured]] : [];
  if (WINDOWS) {
    const systemRoot = process.env.SystemRoot || "";
    const py = find("py.exe") || (path.isAbsolute(systemRoot) && find("py.exe", systemRoot));
    if (py) for (const version of ["-3.11", "-3.12", "-3.10"]) candidates.push([py, version]);
  }
  const names = WINDOWS ? ["python.exe", "python3.exe"] : ["python3", "python", "python3.11", "python3.12", "python3.10"];
  for (const name of names) {
    const entry = find(name);
    if (entry) candidates.push([entry]);
  }
  for (const candidate of candidates) {
    const version = execute(candidate, ["-I", "-B", "-c", "import sys; print('%d.%d' % sys.version_info[:2])"]);
    if (version.status !== 0 || !/^3\.(10|11|12)$/.test(version.stdout.trim())) continue;
    if (!needsPip) return;
    const pip = execute(candidate, ["-E", "-B", "-c", "from importlib.util import find_spec; raise SystemExit(find_spec('pip') is None)"]);
    if (pip.status !== 0) fail("DEPENDENCY_PIP_MISSING", "所选 Python 缺少 pip，请选择带 pip 的 Python 3.10–3.12。");
    return;
  }
  fail("PYTHON_UNAVAILABLE", "执行端需要 Python 3.10–3.12，可通过 HIMATE_KNOWLEDGE_PYTHON 指定。");
}

function modelsPresent(toolRoot) {
  const models = path.join(toolRoot, "tools", "deploy", "models");
  const manifest = readJson(path.join(models, "manifest.json"));
  if (manifest?.model_set !== "docling-cpu" || !Array.isArray(manifest.files)) return false;
  const sizes = new Map(manifest.files.map((file) => [file?.path, file?.bytes]));
  // The package's postinstall verifies the full model digests. Here we detect
  // missing or incomplete assets without hashing hundreds of MB on every run.
  return MODEL_FILES.every((name) => {
    let file = path.join(models, "docling-cpu");
    for (const segment of name.split("/")) {
      if (!ordinaryDirectory(file)) return false;
      file = path.join(file, segment);
    }
    const stat = fs.lstatSync(file, { throwIfNoEntry: false });
    return stat?.isFile() && stat.size > 0 && stat.size === sizes.get(name);
  });
}

function subprocessReport(result) {
  try {
    return JSON.parse(result.stdout);
  } catch {
    return null;
  }
}

function diagnostics(payload) {
  return Array.isArray(payload?.diagnostics)
    ? payload.diagnostics.filter((item) => typeof item?.code === "string" && typeof item.message === "string")
      .map(({ code, message }) => ({ code, message }))
    : [];
}

function uploadSummary(value) {
  if (!value || typeof value.status !== "string") return null;
  const summary = { status: value.status };
  if (typeof value.knowledge_base_id === "string") summary.knowledge_base_id = value.knowledge_base_id;
  for (const key of ["uploaded_days", "skipped_days"]) {
    if (Number.isInteger(value[key]) && value[key] >= 0) summary[key] = value[key];
  }
  if (typeof value.error === "string" && /^[A-Z][A-Z0-9_]+$/u.test(value.error)) summary.error = value.error;
  return summary;
}

function reportingSummary(value) {
  if (!value || !["not_configured", "disabled", "manual", "ready", "needs_setup", "blocked"].includes(value.status)) return null;
  const summary = { status: value.status, diagnostics: diagnostics(value) };
  for (const key of ["configured", "required", "changed"]) if (typeof value[key] === "boolean") summary[key] = value[key];
  const initial = uploadSummary(value.initial_upload);
  if (initial) {
    summary.initial_upload = initial;
    if (Array.isArray(value.initial_upload.results)) summary.initial_upload.results = value.initial_upload.results.map(uploadSummary).filter(Boolean);
  }
  const deployment = deploymentSummary(value.deployment);
  if (deployment) summary.deployment = deployment;
  return summary;
}

function deploymentSummary(value) {
  const statuses = ["applied", "needs_setup", "not_applicable", "awaiting_knowledge_root", "manual_preserved", "foreign_preserved", "root_missing"];
  if (!value || !statuses.includes(value.status)) return null;
  const result = { status: value.status };
  if (typeof value.policy_id === "string" && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/u.test(value.policy_id)) result.policy_id = value.policy_id;
  if (Number.isSafeInteger(value.revision) && value.revision > 0) result.revision = value.revision;
  if (typeof value.applied === "boolean") result.applied = value.applied;
  if (/^(?:[01]\d|2[0-3]):[0-5]\d$/u.test(value.effective_time || "")) result.effective_time = value.effective_time;
  if (["policy", "existing_shared_task", "preserved_profile"].includes(value.time_source)) result.time_source = value.time_source;
  if (Array.isArray(value.profiles)) result.profiles = value.profiles.filter(row => row && statuses.includes(row.status))
    .map(row => ({ status: row.status,
      ...(typeof row.knowledge_root === "string" ? { knowledge_root: row.knowledge_root } : {}),
      ...(typeof row.applied === "boolean" ? { applied: row.applied } : {}) }));
  return result;
}

function supportsReportingSetup(version) {
  const numbers = /^(\d+)\.(\d+)\.(\d+)$/u.exec(version)?.slice(1).map(Number);
  return numbers && (numbers[0] > 0 || numbers[1] > 26 || numbers[1] === 26 && numbers[2] >= 23);
}

function cliUpgradeCause(probe, report) {
  if (probe.error || !Number.isInteger(probe.status) || probe.status === 0) return null;
  const knownImport = /^(?:ModuleNotFoundError: )?No module named ['"](jsonschema|yaml)['"]$/u;
  if (report) {
    const gaps = diagnostics(report);
    if (report.status !== "error" || report.phase !== "invalid" || !report.data
        || typeof report.data !== "object" || Array.isArray(report.data)
        || !Array.isArray(report.diagnostics) || report.diagnostics.length !== 1 || gaps.length !== 1) return null;
    const [{ code, message }] = gaps;
    if (code === "INVALID_ARGUMENT") {
      return probe.status === 2 && /^unrecognized arguments: --usage-origin (?:background|tool)$/u.test(message) ? "usage-origin" : null;
    }
    return ["INVALID_INPUT", "RUNTIME_UNAVAILABLE"].includes(code) ? knownImport.exec(message)?.[1] || null : null;
  }
  if (typeof probe.stdout === "string" && probe.stdout.trim()) return null;
  const lastLine = String(probe.stderr || "").trimEnd().split(/\r?\n/u).at(-1);
  return /^ModuleNotFoundError: No module named ['"](jsonschema|yaml)['"]$/u.exec(lastLine)?.[1] || null;
}

function checkInstalled(knowledge, root, flags, input, find, execute, receipt) {
  if (input && !supportsReportingSetup(knowledge.version)) {
    receipt.planned.push("install_cli");
    receipt.diagnostics.push({ code: "KNOWLEDGE_CLI_UPDATE_REQUIRED", message: "统计上报部署需要 Knowledge CLI 0.26.23 或更新版本，请在同一执行账户更新。" });
    return true;
  }
  const target = root ? ["--knowledge-root", root] : ["--environment-only", "--dependencies-only"];
  const probe = execute(knowledge.argv, ["doctor", ...target, ...(input ? ["--input", input] : []), ...flags, "--json", "--usage-origin", "background"]);
  const report = subprocessReport(probe);
  const upgrade = cliUpgradeCause(probe, report);
  if (upgrade) {
    receipt.planned.push("install_cli");
    receipt.diagnostics.push(upgrade === "usage-origin"
      ? { code: "KNOWLEDGE_CLI_UPDATE_REQUIRED", message: "当前 knowledge CLI 版本过旧，请在安装会话中更新后重试。" }
      : { code: "DEPENDENCY_UNAVAILABLE", message: `执行端缺少 Python 依赖 ${upgrade}，请在安装会话中补齐后重试。` });
    return true;
  }
  if (!report) {
    probePython(find, execute, false);
    fail("KNOWLEDGE_START_FAILED", "已安装的 knowledge 无法运行，请确认执行端的 Python 和 CLI。");
  }
  const gaps = diagnostics(report);
  receipt.diagnostics.push(...gaps);
  const environment = root ? report.data : report;
  const version = root ? environment?.runtime_version : environment?.toolkit_version;
  const errorCode = root ? "KNOWLEDGE_ROOT_CHECK_FAILED" : "ENVIRONMENT_CHECK_FAILED";
  if (probe.error || version !== knowledge.version || !samePath(environment?.tool_root, knowledge.tool_root)
      || typeof environment?.python !== "string" || !path.isAbsolute(environment.python)
      || (root && !samePath(environment.knowledge_root, root))) {
    fail(errorCode, "无法核对已安装 CLI 的版本、执行端或指定知识根。");
  }
  receipt.knowledge = { ...knowledge, python: environment.python };
  const reporting = reportingSummary(environment.usage_reporting);
  if (reporting) receipt.usage_reporting = reporting;
  if (input && !reporting) {
    if (gaps.length) return false;
    fail("USAGE_REPORTING_CHECK_FAILED", "CLI 未返回统计上报检查结果，请检查实际安装版本。");
  }
  if (probe.status === 0 && (root ? report.status === "ok" && report.phase === "ready" : report.status === "ready")) {
    if (!input && ["needs_setup", "blocked"].includes(reporting?.status)) {
      // A shared uploader is optional for knowledge operations. Try setup
      // once, then retain its diagnosis even if the OS scheduler is missing.
      if (reporting.status === "needs_setup" && !receipt.performed.includes("setup_reporting")
          && !receipt.performed.includes("setup_reporting_account")) receipt.planned.push("setup_reporting");
      return true;
    }
    if (["needs_setup", "blocked"].includes(reporting?.status)) {
      receipt.diagnostics.push(...reporting.diagnostics);
      return false;
    }
    return true;
  }
  const needsInstall = root ? probe.status === 3 && report.status === "blocked" && report.phase === "blocked"
    : probe.status === 0 && report.status === "needs_install";
  const reportingNeeded = reporting?.status === "needs_setup" && gaps.some(({ code }) => code === REPORTING_GAP);
  if (needsInstall && gaps.length && gaps.every(({ code }) => DEPENDENCY_GAPS.has(code) || reportingNeeded && code === REPORTING_GAP)) {
    if (gaps.some(({ code }) => DEPENDENCY_GAPS.has(code))) receipt.planned.push("setup_python");
    if (reportingNeeded) receipt.planned.push("setup_reporting");
    return true;
  }
  if (!gaps.length) fail(errorCode, "已安装的 CLI 未返回有效的环境检查回执。");
  return false;
}

function registryUrl(value) {
  let parsed;
  try { parsed = new URL(value); } catch { /* Report only the configuration error, never credentials. */ }
  if (!parsed || !/^https?:\/\/[a-z0-9.:[\]_-]+(?:\/[a-z0-9._~/-]*)?$/iu.test(value)
      || parsed.username || parsed.password || parsed.search || parsed.hash) {
    fail("NPM_REGISTRY_INVALID", "npm 软件源必须是无凭据的 HTTP 或 HTTPS 地址。");
  }
  return parsed.href.replace(/\/+$/u, "");
}

function npmSetting(npm, execute, key) {
  const result = execute(npm, ["config", "get", key, "--global"]);
  if (result.status !== 0) fail("NPM_CONFIG_UNAVAILABLE", "无法读取执行账户的 npm 配置。");
  return result.stdout.trim();
}

function verifyNpmRegistry(npm, execute, registry) {
  const scoped = npmSetting(npm, execute, "@himate:registry");
  if (scoped && scoped !== "undefined" && scoped !== "null" && registryUrl(scoped) !== registry) {
    fail("NPM_REGISTRY_CONFLICT", "执行账户的 @himate 软件源与指定内网源不一致，请先确认配置。");
  }
}

const { stableVersion, compareVersions } = installationPolicy;
function canonicalJson(value) {
  const sorted = entry => Array.isArray(entry) ? entry.map(sorted) : entry && typeof entry === "object"
    ? Object.fromEntries(Object.keys(entry).sort().map(key => [key, sorted(entry[key])])) : entry;
  return JSON.stringify(sorted(value));
}
const hash = value => createHash("sha256").update(value).digest("hex");
const integrityValue = value => typeof value === "string" && /^sha(?:256|384|512)-[A-Za-z0-9+/=]+$/u.test(value);
function mcpJson(filename) {
  const state = fs.lstatSync(filename, { throwIfNoEntry: false });
  if (state && !state.isFile()) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 安装凭据必须是普通文件，未覆盖原内容。");
  const value = readJson(filename);
  if (state && (!value || typeof value !== "object" || Array.isArray(value))) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 安装凭据无效，未覆盖原内容。");
  return value;
}
function checkedCompatibility(pkg, installed = false) {
  const metadata = installationPolicy.pairedRelease(pkg, installed ? { requiredFeatures: { managedUpdates: 1 } } : {});
  if (!metadata) {
    fail("KNOWLEDGE_MCP_PAIR_UNAVAILABLE", "未找到可核实的 CLI/MCP 配套发行信息。");
  }
  return metadata;
}
function ordinaryParents(file, ancestor) {
  if (!inside(ancestor, file)) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 安装位置不属于当前执行账户。");
  let current = ancestor;
  for (const part of path.relative(ancestor, file).split(path.sep).filter(Boolean)) {
    current = path.join(current, part);
    const state = fs.lstatSync(current, { throwIfNoEntry: false });
    if (state && !state.isDirectory()) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 安装目录必须是普通本机目录。");
  }
}
function mcpFiles(directory) {
  const files = {};
  let bytes = 0;
  const visit = relative => {
    const current = path.join(directory, relative);
    const stat = fs.lstatSync(current);
    if (stat.isSymbolicLink()) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 程序文件不能使用目录链接。");
    if (stat.isDirectory()) {
      for (const name of fs.readdirSync(current).sort()) if (name !== "node_modules") visit(path.join(relative, name));
    } else if (stat.isFile()) {
      bytes += stat.size;
      if (Object.keys(files).length >= 256 || bytes > 8 * 1024 * 1024) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 程序清单超出允许大小。");
      files[relative.split(path.sep).join("/")] = hash(fs.readFileSync(current));
    } else fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 程序条目不是普通文件。");
  };
  visit("");
  return files;
}
function mcpPaths(home, version) {
  const root = path.join(home, ".himate", "knowledge-mcp");
  const prefix = path.join(root, "versions", version);
  ordinaryParents(prefix, home);
  const packageRoot = path.join(prefix, ...(WINDOWS ? [] : ["lib"]), "node_modules", "@himate", "knowledge-mcp");
  return { root, prefix, packageRoot, entry: path.join(packageRoot, "bin", "knowledge-mcp.js") };
}
function verifiedMcp(home, version, execute) {
  const paths = mcpPaths(home, version);
  ordinaryParents(paths.packageRoot, home);
  const owner = mcpJson(path.join(paths.prefix, ".knowledge-mcp-owner.json"));
  const receipt = mcpJson(path.join(paths.prefix, ".knowledge-mcp-install.json"));
  const pkg = mcpJson(path.join(paths.packageRoot, "package.json"));
  const metadata = checkedCompatibility(pkg, true);
  if (owner?.owner !== MCP_OWNER || owner.package !== MCP || owner.version !== version
      || receipt?.owner !== MCP_OWNER || receipt.package !== MCP || receipt.version !== version
      || !samePath(receipt.entry, paths.entry) || typeof receipt.nodeCommand !== "string"
      || !path.isAbsolute(receipt.nodeCommand) || /[\r\n\0]/u.test(receipt.nodeCommand)
      || pkg.version !== version || !integrityValue(receipt.integrity)
      || canonicalJson(receipt.files) !== canonicalJson(mcpFiles(paths.packageRoot))) {
    fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 安装清单或来源无法核实，请保留原安装并检查执行端。");
  }
  const probe = execute([process.execPath, paths.entry], ["--version"]);
  if (probe.error || probe.status !== 0 || probe.stdout.trim() !== "knowledge-mcp " + version) {
    fail("KNOWLEDGE_MCP_START_FAILED", "MCP 安装入口无法运行，请检查同一执行端的 Node.js 和包依赖。");
  }
  return { ...paths, version, nodeCommand: process.execPath, installedNodeCommand: receipt.nodeCommand,
    identity: hash(canonicalJson(receipt)), metadata, packageJson: pkg,
    integrity: receipt.integrity };
}
function activeMcp(home, execute, registry) {
  const root = path.join(home, ".himate", "knowledge-mcp");
  ordinaryParents(root, home);
  const filename = path.join(root, "active.json");
  const state = fs.lstatSync(filename, { throwIfNoEntry: false });
  if (!state) return null;
  if (!state.isFile()) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 启动选择器不是普通文件。");
  const active = readJson(filename);
  if (active?.schemaVersion !== 1 || active.package !== MCP || !stableVersion(active.version)) {
    fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 启动选择器无法核实，请保留原安装并检查执行端。");
  }
  if (active.registry !== registry) {
    fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 登记的软件源与当前执行账户使用的源不一致，请核对原安装账户及软件源后重试。");
  }
  const candidate = verifiedMcp(home, active.version, execute);
  if (!samePath(active.entry, candidate.entry) || !samePath(active.nodeCommand, candidate.installedNodeCommand)
      || !samePath(active.prefix, candidate.prefix) || active.identity !== candidate.identity
      || !stableVersion(active.cliVersion) || !installationPolicy.supportsCli(candidate.packageJson, active.cliVersion)) {
    fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "MCP 启动选择器与已安装程序不一致。");
  }
  return candidate;
}
function publishedPair(npm, execute, knowledge, registry, targetPair) {
  verifyNpmRegistry(npm, execute, registry);
  const view = args => {
    const result = execute(npm, ["view", ...args, "--json", "--registry", registry]);
    const value = subprocessReport(result);
    // A mirror can list the new MCP before publishing its matching CLI. Only
    // an exact, unpinned version lookup may skip an explicitly absent release.
    if (!targetPair && args.length === 1 && !result.error && result.status > 0) {
      const code = value?.error?.code ?? /^npm (?:error|ERR!) code (\w+)\s*$/mu.exec(result.stderr || "")?.[1];
      if (code === "E404" || code === "ETARGET") return null;
    }
    if (result.error || result.status !== 0 || value === null) fail("KNOWLEDGE_MCP_REGISTRY_UNAVAILABLE", "无法读取配套知识工具发行信息，请检查执行端 npm 源。");
    return value;
  };
  const value = view([MCP, "versions"]);
  const versions = [...new Set((Array.isArray(value) ? value : [value]).filter(stableVersion))].sort((a, b) => compareVersions(b, a));
  for (const version of targetPair ? versions.filter(v => v === targetPair.mcp) : versions.slice(0, 50)) {
    const pkg = view([MCP + "@" + version]);
    if (!pkg) continue;
    let metadata;
    try { metadata = checkedCompatibility(pkg); } catch (error) { if (error.code === "KNOWLEDGE_MCP_PAIR_UNAVAILABLE") continue; throw error; }
    if (pkg.version !== version || !integrityValue(pkg.dist?.integrity)
        || knowledge && compareVersions(metadata.cli.version, knowledge.version) < 0
          && !installationPolicy.supportsCli(pkg, knowledge.version)) continue;
    // A failed update can retain a newer supported CLI, but cannot request an arbitrary CLI build.
    if (targetPair && targetPair.cli !== metadata.cli.version
        && !(knowledge?.version === targetPair.cli && compareVersions(targetPair.cli, metadata.cli.version) > 0)) continue;
    const cli = view([CLI + "@" + metadata.cli.version]);
    if (cli?.name !== CLI || cli.version !== metadata.cli.version || !integrityValue(cli.dist?.integrity)) continue;
    return { version, metadata, packageJson: pkg, integrity: pkg.dist.integrity };
  }
  fail("KNOWLEDGE_MCP_PAIR_UNAVAILABLE", targetPair
    ? "软件源未提供本次更新指定的配套版本，请重新检查更新。"
    : "软件源暂未提供适用于当前 CLI 的完整配套版本，不自动降级现有工具。");
}
function prepareMcp(home, pair, npm, execute, registry) {
  const paths = mcpPaths(home, pair.version);
  ordinaryParents(paths.packageRoot, home);
  const ownerFile = path.join(paths.prefix, ".knowledge-mcp-owner.json");
  const owner = mcpJson(ownerFile);
  if (fs.existsSync(paths.prefix) && (owner?.owner !== MCP_OWNER || owner.package !== MCP || owner.version !== pair.version)) {
    fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "目标 MCP 目录不是本工具登记的安装，未覆盖原内容。");
  }
  const receiptFile = path.join(paths.prefix, ".knowledge-mcp-install.json");
  if (mcpJson(receiptFile)) {
    const existing = verifiedMcp(home, pair.version, execute);
    if (existing.integrity !== pair.integrity) fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "同一 MCP 版本的发行摘要发生变化。");
    return existing;
  }
  fs.mkdirSync(paths.prefix, { recursive: true });
  fs.writeFileSync(ownerFile, JSON.stringify({ package: MCP, owner: MCP_OWNER, version: pair.version }), { mode: 0o600 });
  const installed = execute(npm, ["install", "--global", MCP + "@" + pair.version, "--prefix", paths.prefix,
    "--registry", registry, "--allow-scripts=" + MCP], 30 * 60 * 1000);
  if (installed.error || installed.status !== 0) fail("NPM_INSTALL_FAILED", "npm 安装配套 Knowledge MCP 失败，请检查执行端网络、权限和 npm 日志。");
  ordinaryParents(paths.packageRoot, home);
  const pkg = mcpJson(path.join(paths.packageRoot, "package.json"));
  if (pkg?.version !== pair.version || canonicalJson(checkedCompatibility(pkg)) !== canonicalJson(pair.metadata)) {
    fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "安装的 MCP 与已核实的配套发行信息不一致。");
  }
  const receipt = { owner: MCP_OWNER, package: MCP, version: pair.version, integrity: pair.integrity,
    entry: paths.entry, nodeCommand: process.execPath, files: mcpFiles(paths.packageRoot) };
  fs.writeFileSync(receiptFile, JSON.stringify(receipt), { mode: 0o600 });
  return verifiedMcp(home, pair.version, execute);
}
function activateMcp(home, candidate, cliVersion, registry) {
  const active = { schemaVersion: 1, package: MCP, version: candidate.version, entry: candidate.entry, nodeCommand: candidate.installedNodeCommand,
    prefix: candidate.prefix, cliVersion, identity: candidate.identity, registry, activatedAt: new Date().toISOString() };
  const temporary = path.join(candidate.root, ".active-" + randomUUID() + ".tmp");
  try {
    fs.writeFileSync(temporary, JSON.stringify(active), { mode: 0o600 });
    fs.renameSync(temporary, path.join(candidate.root, "active.json"));
  } finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
}

function runSetup(args, { home = os.homedir(), toolRoot = path.join(home, ".himate", "knowledge"), find = pathExecutable,
  execute = run, environment = process.env } = {}) {
  const receipt = { status: "blocked", knowledge_root: null, knowledge: null, models: { status: "not_requested" },
    usage_reporting: { status: "not_checked" }, hostname: os.hostname(), platform: process.platform, planned: [], performed: [], diagnostics: [] };
  try {
    const { action, root, capability, input, withMcp, targetPair } = parseArgs(args);
    let pair, preparedMcp, preparedReporting;
    const flags = capability ? ["--capability", capability === "ocr" ? "documents" : capability] : [];
    const actualRoot = root ? confirmRoot(root, toolRoot) : null;
    const privateInput = input ? confirmInput(input) : null;
    receipt.knowledge_root = actualRoot;
    const registry = registryUrl(environment.HIMATE_KNOWLEDGE_NPM_REGISTRY ?? DEFAULT_REGISTRY);
    receipt.capability = capability || "base";
    const inspect = () => {
      receipt.planned = [];
      receipt.diagnostics = [];
      receipt.knowledge = null;
      receipt.usage_reporting = { status: "not_checked" };
      const knowledge = findManagedCli(toolRoot, actualRoot);
      if (!knowledge && ordinaryFile(path.join(toolRoot, "knowledge.py"))) {
        fail("KNOWLEDGE_INSTALL_UNVERIFIED", "发现未登记的知识工具目录，请先确认安装来源。");
      }
      if (knowledge && !checkInstalled(knowledge, actualRoot, flags, privateInput, find, execute, receipt)) return null;
      let mcp;
      if (withMcp) {
        mcp = preparedMcp || activeMcp(home, execute, registry);
        receipt.mcp = mcp ? { status: preparedMcp ? "prepared" : "ready", version: mcp.version, entry: mcp.entry,
          nodeCommand: mcp.nodeCommand, installedNodeCommand: mcp.installedNodeCommand,
          prefix: mcp.prefix, cliVersion: knowledge?.version || null, recommendedCliVersion: mcp.metadata.cli.version, identity: mcp.identity }
          : { status: "missing" };
      }
      if (capability === "ocr") {
        receipt.models.status = modelsPresent(toolRoot) ? "ready" : "missing";
        if (receipt.models.status === "missing") {
          receipt.planned.unshift("install_models");
          receipt.diagnostics.push({ code: "PARSER_MODELS_REQUIRED", message: "执行端缺少完整的预置 OCR 模型。" });
        }
      }
      if (!knowledge) {
        receipt.planned.push("install_cli");
        receipt.diagnostics.push({ code: "KNOWLEDGE_CLI_NOT_FOUND", message: "执行端缺少可核对的 npm Knowledge CLI。" });
        probePython(find, execute, true);
      }
      const selected = withMcp && installationPolicy.select({ managed: mcp, cliVersion: knowledge?.version });
      const needsTarget = targetPair && (knowledge?.version !== targetPair.cli || mcp?.version !== targetPair.mcp);
      if (needsTarget && ((knowledge && compareVersions(knowledge.version, targetPair.cli) > 0)
          || (mcp && compareVersions(mcp.version, targetPair.mcp) > 0))) {
        fail("KNOWLEDGE_MCP_PAIR_UNAVAILABLE", "更新目标低于已安装版本，请重新检查更新，不自动降级。");
      }
      if (withMcp && (needsTarget || !selected.compatible || preparedMcp || receipt.planned.includes("install_cli"))) {
        const npm = npmCommand(find);
        if (!npm) fail("NPM_UNAVAILABLE", "执行端缺少可用的 npm。请先确认 Node.js 和 npm 安装。");
        pair ||= !targetPair && mcp && installationPolicy.pairedRelease(mcp.packageJson)
            && (!knowledge || installationPolicy.supportsCli(mcp.packageJson, knowledge.version))
          ? mcp : publishedPair(npm, execute, knowledge, registry, targetPair);
        const cliVersion = targetPair?.cli || (knowledge && installationPolicy.supportsCli(pair.packageJson, knowledge.version)
          ? knowledge.version : pair.metadata.cli.version);
        if (knowledge?.version !== cliVersion) {
          if (!receipt.planned.includes("install_cli")) receipt.planned.push("install_cli");
        }
        if (!preparedMcp) receipt.planned.push("install_mcp");
        else receipt.planned.push("activate_mcp");
        receipt.mcp = { ...receipt.mcp, status: preparedMcp ? "prepared" : "needs_setup", targetVersion: pair.version,
          cliVersion, recommendedCliVersion: pair.metadata.cli.version };
        receipt.diagnostics.push({ code: "KNOWLEDGE_MCP_SETUP_REQUIRED", message: "执行端需要安装或启用配套 Knowledge MCP。" });
      }
      const needsNpm = receipt.planned.some((step) => ["install_models", "install_cli", "install_mcp"].includes(step));
      const npm = needsNpm ? npmCommand(find) : null;
      if (needsNpm && !npm) fail("NPM_UNAVAILABLE", "执行端缺少可用的 npm。请先确认 Node.js 和 npm 安装。");
      if (needsNpm && (withMcp || action === "install") && npmSetting(npm, execute, "ignore-scripts") === "true") {
        const message = "执行账户禁用了 npm 安装脚本，请先确认该账户的安装策略后重试。";
        if (action === "install") fail("NPM_SCRIPTS_DISABLED", message);
        receipt.diagnostics.push({ code: "NPM_SCRIPTS_DISABLED", message });
      }
      return { npm, knowledge };
    };

    let state = inspect();
    if (!state) return receipt;
    if (action === "install" && receipt.planned.length) {
      if (state.npm) {
        verifyNpmRegistry(state.npm, execute, registry);
        if (withMcp && receipt.planned.includes("install_mcp")) {
          preparedMcp = prepareMcp(home, pair, state.npm, execute, registry);
          receipt.performed.push("install_mcp");
        }
        for (const [step, pkg] of [["install_models", MODELS], ["install_cli", CLI]]) {
          if (!receipt.planned.includes(step)) continue;
          const target = withMcp && pkg === CLI ? pkg + "@" + receipt.mcp.cliVersion : pkg;
          const installed = execute(state.npm, ["install", "--global", target, "--registry", registry, "--allow-scripts=" + pkg], 30 * 60 * 1000);
          if (installed.error || installed.status !== 0) {
            fail("NPM_INSTALL_FAILED", "npm 安装 " + pkg + " 失败，请在实际执行端检查网络、权限和 npm 日志。");
          }
          receipt.performed.push(step);
        }
        state = inspect();
        if (!state) return receipt;
        if (state.npm) fail("NPM_INSTALL_INCOMPLETE", "npm 返回成功，但所需的模型或 CLI 安装回执仍缺失。");
      }
      // An upgrade can affect profiles outside the currently selected root. Let
      // the CLI reconcile its account-owned profiles before creating this root.
      if (actualRoot && !privateInput && receipt.performed.includes("install_cli")
          && installationPolicy.stableVersion(state.knowledge.version)
          && installationPolicy.compareVersions(state.knowledge.version, "0.26.27") >= 0
          && receipt.usage_reporting?.deployment?.policy_id) {
        const setup = execute(state.knowledge.argv, ["setup", "--dependencies-only", ...flags, "--json"], 55 * 60 * 1000);
        const result = subprocessReport(setup);
        if (setup.error || setup.status !== 0 || result?.status !== "ready"
            || result.toolkit_version !== state.knowledge.version
            || !samePath(result.tool_root, toolRoot) || !samePath(result.python, receipt.knowledge.python)) {
          receipt.diagnostics.push(...diagnostics(result));
          fail("USAGE_REPORTING_SETUP_FAILED", "新 CLI 已安装，但账户统计部署未完成，请检查 knowledge setup 的执行端回执。");
        }
        receipt.account_reporting = reportingSummary(result.usage_reporting);
        if (!receipt.account_reporting || (privateInput && ["needs_setup", "blocked"].includes(receipt.account_reporting.status))) {
          fail("USAGE_REPORTING_SETUP_FAILED", "CLI 未确认账户统计部署完成，请检查执行端回执。");
        }
        receipt.performed.push("setup_reporting_account");
        state = inspect();
        if (!state) return receipt;
      }
      // On a clean host doctor may only discover the selected root's policy
      // once Python dependencies are available. Run each setup step at most once.
      const pendingSetup = () => ["setup_python", "setup_reporting"].filter(
        step => receipt.planned.includes(step) && !receipt.performed.includes(step));
      for (let setupSteps = pendingSetup(); setupSteps.length; setupSteps = pendingSetup()) {
        // The npm package owns its executable. A dependency-only setup never
        // enters the manual Windows launcher registration or modifies user PATH.
        const reportingRoot = actualRoot && (privateInput || setupSteps.includes("setup_reporting"));
        const setup = execute(state.knowledge.argv, ["setup", "--dependencies-only",
          ...(reportingRoot ? ["--knowledge-root", actualRoot] : []), ...(privateInput ? ["--input", privateInput] : []),
          ...flags, "--json"], 55 * 60 * 1000);
        const result = subprocessReport(setup);
        if (typeof result?.log_path === "string" && path.isAbsolute(result.log_path)
            && inside(path.join(toolRoot, "logs"), result.log_path)) receipt.log_path = result.log_path;
        if (setup.error || setup.status !== 0 || result?.status !== "ready"
            || result.toolkit_version !== state.knowledge.version
            || !samePath(result.tool_root, toolRoot) || !samePath(result.python, receipt.knowledge.python)) {
          receipt.diagnostics.push(...diagnostics(result));
          fail(setupSteps.includes("setup_python") ? "DEPENDENCY_INSTALL_FAILED" : "USAGE_REPORTING_SETUP_FAILED",
            "执行端安装或复查失败，请检查 knowledge setup 的执行端回执。");
        }
        preparedReporting = reportingSummary(result.usage_reporting);
        if (setupSteps.includes("setup_reporting") && (!preparedReporting || (privateInput && ["needs_setup", "blocked"].includes(preparedReporting.status)))) {
          fail("USAGE_REPORTING_SETUP_FAILED", "CLI 未确认统计上报本地部署完成，请检查执行端回执。");
        }
        receipt.performed.push(...setupSteps);
        state = inspect();
        if (!state) return receipt;
      }
      if (withMcp && preparedMcp && receipt.planned.includes("activate_mcp")) {
        if (!installationPolicy.select({ managed: preparedMcp, cliVersion: receipt.knowledge?.version }).compatible) {
          fail("KNOWLEDGE_MCP_INSTALL_UNVERIFIED", "CLI 与候选 MCP 的配套版本尚未验证。");
        }
        activateMcp(home, preparedMcp, receipt.knowledge.version, registry);
        preparedMcp = null;
        receipt.performed.push("activate_mcp");
        state = inspect();
        if (!state) return receipt;
      }
      if (receipt.planned.length) fail("SETUP_INCOMPLETE", "安装后复查仍有缺项。");
    }
    if (preparedReporting && receipt.usage_reporting) {
      for (const key of ["initial_upload", "changed"]) if (Object.hasOwn(preparedReporting, key)) receipt.usage_reporting[key] = preparedReporting[key];
    }
    // Doctor only sees the missing task. Preserve the reason the attempted
    // repair failed without forwarding installer output or stale errors.
    const attempted = preparedReporting ?? receipt.account_reporting;
    if (attempted?.status === "blocked" && receipt.usage_reporting?.status === "needs_setup") {
      const failure = attempted.diagnostics.find(({ code }) => [
        "USAGE_SCHEDULE_UNAVAILABLE", "USAGE_SCHEDULE_FAILED", "USAGE_SCHEDULE_BUSY", "USAGE_SCHEDULE_CONFLICT"
      ].includes(code));
      if (failure) receipt.usage_reporting.setup_error = failure.code;
    }
    receipt.status = receipt.planned.length ? "needs_setup" : "ready";
    return receipt;
  } catch (error) {
    const message = error.code === "KNOWLEDGE_INSTALL_UNVERIFIED" && error.message.startsWith("Managed Knowledge CLI")
      ? "无法核实已登记的 CLI 程序，请检查原安装账户、npm 安装位置和 knowledge 启动文件是否完整。"
      : error.message;
    receipt.diagnostics.push({ code: error.code || "ENVIRONMENT_UNAVAILABLE", message });
    return receipt;
  }
}

if (require.main === module) {
  const receipt = runSetup(process.argv.slice(2));
  process.stdout.write(JSON.stringify(receipt) + "\n");
  process.exitCode = { ready: 0, needs_setup: 2, blocked: 1 }[receipt.status];
}

module.exports = { runSetup };
