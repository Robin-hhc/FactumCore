"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { runSetup } = require("../../skills/hs-knowledge-setup/scripts/setup.cjs");

const CLI = "@himate/knowledge-cli";
const MODELS = "@himate/knowledge-models";
const MCP = "@himate/knowledge-mcp";
const REGISTRY = "http://100.102.196.131:4873";
const VERSION = require("../../../himate-tools/knowledge-cli/package.json").version;
const manifest = require("../../../himate-tools/knowledge-cli/distribution/models/manifest.json");

function write(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, typeof value === "string" ? value : JSON.stringify(value));
}

function fixture(t) {
  const temp = fs.realpathSync(os.tmpdir());
  const base = fs.mkdtempSync(path.join(temp, "hs-setup-"));
  t.after(() => {
    assert.equal(path.dirname(fs.realpathSync(base)), temp);
    assert.match(path.basename(base), /^hs-setup-[a-z0-9]+$/i);
    fs.rmSync(base, { recursive: true, force: true });
  });
  const toolRoot = path.join(base, "user tools", "knowledge");
  const root = path.join(base, "chosen 知识库");
  fs.mkdirSync(path.join(root, "docs-raw"), { recursive: true });
  fs.mkdirSync(path.join(root, "knowledge"));
  write(path.join(root, "config.yml"), "schema_version: '2.0'\n");
  const packageRoot = path.join(base, "npm prefix", "node_modules", "@himate", "knowledge-cli");
  const dispatcher = path.join(packageRoot, "distribution", "npm", "knowledge.js");
  const bin = path.join(base, "npm executable");
  const npm = path.join(bin, process.platform === "win32" ? "npm.cmd" : "npm");
  const python = path.join(base, "isolated python");
  write(path.join(bin, "node_modules", "npm", "bin", "npm-cli.js"), "test only");
  write(path.join(bin, "node_modules", "npm", "package.json"), { name: "npm" });

  const state = { dependencies: false, documents: false, libreOfficeGap: null, pip: true, cliInstallError: false,
    brokenConfig: false, registry: "undefined", reportedRoot: root, setupPython: python };
  const probes = [];
  const installCli = (version = VERSION) => {
    state.cliVersion = version;
    write(path.join(toolRoot, "knowledge.py"), "# fixture");
    write(path.join(toolRoot, "runtime", "manifest.json"), { version });
    write(path.join(packageRoot, "package.json"), { name: CLI, version, bin: { knowledge: "distribution/npm/knowledge.js" } });
    const script = "// dispatcher test fixture";
    write(dispatcher, script);
    write(path.join(toolRoot, ".install.json"), { package: CLI, version, packageRoot,
      launcherSha256: createHash("sha256").update(script).digest("hex") });
  };
  const installModels = () => {
    const modelsRoot = path.join(toolRoot, "tools", "deploy", "models");
    const files = manifest.files.map(({ path: file }) => ({ path: file, bytes: 2 }));
    for (const { path: file } of files) write(path.join(modelsRoot, "docling-cpu", file), "ok");
    write(path.join(modelsRoot, "manifest.json"), { model_set: "docling-cpu", files });
  };
  const respond = (payload, status = 0) => ({ status, stdout: typeof payload === "string" ? payload : JSON.stringify(payload) });
  const execute = (argv, args) => {
    probes.push(args);
    if (args.length >= 3 && args.includes("-c")) return respond(args.at(-1).includes("find_spec") ? "" : "3.12", state.pip || !args.at(-1).includes("find_spec") ? 0 : 1);
    if (args[0] === "config") return respond(args[2] === "@himate:registry" ? state.registry : "false");
    if (args[0] === "install") {
      assert.deepEqual(args.slice(3), ["--registry", state.expectedRegistry || REGISTRY, "--allow-scripts=" + args[2]]);
      if (args[2] === MODELS) installModels();
      if (args[2] === CLI && state.cliInstallError) return respond("", 1);
      if (args[2] === CLI) {
        installCli();
        if (!state.keepDoctorFailure) state.doctorFailure = null;
      }
      return respond("");
    }
    assert.deepEqual(argv, [process.execPath, dispatcher]);
    const scope = args.includes("--capability") ? args[args.indexOf("--capability") + 1] : null;
    assert.ok([null, "documents", "libreoffice"].includes(scope));
    const flags = scope ? ["--capability", scope] : [];
    if (args[0] === "doctor") {
      assert.deepEqual(args.slice(-3), ["--json", "--usage-origin", "background"]);
      if (state.doctorFailure && (!state.failureNeedsUsageOrigin || args.includes("--usage-origin"))) return state.doctorFailure;
    }
    const report = { status: "ready", toolkit_version: state.cliVersion, tool_root: toolRoot, python, diagnostics: [] };
    if (!state.dependencies) report.diagnostics.push({ code: "DEPENDENCY_UNAVAILABLE", message: "missing locked dependency" });
    if (scope && !state.documents) report.diagnostics.push({ code: "DEPENDENCY_UNAVAILABLE", message: "missing Docling" });
    if (!state.pip && report.diagnostics.length) report.diagnostics.push({ code: "DEPENDENCY_PIP_MISSING", message: "missing pip" });
    if (scope === "libreoffice" && state.libreOfficeGap) report.diagnostics.push({ code: state.libreOfficeGap, message: "LibreOffice unavailable" });
    if (report.diagnostics.length) report.status = "needs_install";
    if (args[0] === "--version") return respond("knowledge " + state.cliVersion);
    if (args[0] === "setup") {
      assert.deepEqual(args, ["setup", "--dependencies-only", ...flags, "--json"]);
      state.dependencies = true;
      if (scope) state.documents = true;
      if (scope === "libreoffice") state.libreOfficeGap = null;
      return respond({ ...report, status: "ready", python: state.setupPython, diagnostics: [] });
    }
    if (args.includes("--environment-only")) {
      assert.deepEqual(args, ["doctor", "--environment-only", "--dependencies-only", ...flags, "--json", "--usage-origin", "background"]);
      return respond(report);
    }
    assert.deepEqual(args, ["doctor", "--knowledge-root", root, ...flags, "--json", "--usage-origin", "background"]);
    const valid = report.status === "ready" && !state.brokenConfig;
    return respond({
      status: valid ? "ok" : "blocked", phase: valid ? "ready" : "blocked",
      data: { knowledge_root: state.reportedRoot, tool_root: toolRoot, python, runtime_version: state.cliVersion },
      diagnostics: state.brokenConfig ? [{ code: "CONFIG_INVALID", message: "invalid config" }] : report.diagnostics,
    }, valid ? 0 : 3);
  };
  const context = { toolRoot, execute, environment: {}, find: (name) => name.startsWith("npm") ? npm : name.startsWith("python") ? python : null };
  const setup = (action, scope) => runSetup([action, "--knowledge-root", root,
    ...(scope ? ["--capability", scope] : []), "--json"], context);
  const changes = () => probes.filter(([action]) => action === "install" || action === "setup");
  return { setup, root, toolRoot, context, state, installCli, installModels, changes, dispatcher, probes };
}

function mcpFixture(t, create = fixture) {
  const f = create(t);
  const home = path.join(path.dirname(path.dirname(f.toolRoot)), "MCP account");
  const activeFile = path.join(home, ".himate", "knowledge-mcp", "active.json");
  const original = f.context.execute;
  const calls = [];
  const compatibility = { contract: "knowledge/1", cli: { version: VERSION, range: ">=0.26.21 <0.27.0" }, managedUpdates: 1, requestBudgets: 1 };
  f.state.mcpVersion = "0.4.3";
  f.context.home = home;
  f.context.execute = (argv, args, timeout) => {
    if (args[0] === "view") {
      calls.push(args);
      if (f.state.registryOffline) return { status: 1, stdout: "", stderr: "private registry output" };
      const mcp = { name: MCP, version: f.state.mcpVersion, bin: { "knowledge-mcp": "bin/knowledge-mcp.js" }, knowledgeCompatibility: compatibility,
        dist: { integrity: "sha512-bWNw" } };
      const cli = { name: CLI, version: VERSION, dist: { integrity: "sha512-Y2xp" } };
      if (f.state.invalidPair) mcp.knowledgeCompatibility = { ...compatibility, contract: "unsupported/2" };
      const value = args[1] === MCP && args[2] === "versions" ? ["0.4.1", f.state.mcpVersion] : args[1] === MCP + "@" + f.state.mcpVersion ? mcp
        : args[1] === MCP + "@0.4.1" ? { name: MCP, version: "0.4.1" }
        : args[1] === CLI + "@" + VERSION ? cli : null;
      assert.notEqual(value, null, JSON.stringify(args));
      return { status: 0, stdout: JSON.stringify(value) };
    }
    if (args[0] === "install" && args[2]?.startsWith(MCP + "@")) {
      calls.push(args);
      const prefix = args[args.indexOf("--prefix") + 1];
      const packageRoot = path.join(prefix, ...(process.platform === "win32" ? [] : ["lib"]), "node_modules", "@himate", "knowledge-mcp");
      write(path.join(packageRoot, "package.json"), { name: MCP, version: f.state.mcpVersion, bin: { "knowledge-mcp": "bin/knowledge-mcp.js" },
        knowledgeCompatibility: compatibility });
      write(path.join(packageRoot, "bin", "knowledge-mcp.js"), "// package entry fixture");
      if (f.state.mcpInstallFailure) return { status: 1, stdout: "", stderr: "private installer output" };
      return { status: 0, stdout: "installed" };
    }
    if (args[0] === "install" && args[2] === CLI + "@" + VERSION) {
      calls.push(args);
      if (f.state.cliInstallError) return { status: 1, stdout: "" };
      f.installCli();
      return { status: 0, stdout: "installed" };
    }
    if (args[0] === "--version" && argv[1]?.endsWith(path.join("bin", "knowledge-mcp.js"))) {
      calls.push(["mcp-version", ...argv]);
      return { status: f.state.mcpVersionFailure ? 1 : 0, stdout: "knowledge-mcp " + JSON.parse(fs.readFileSync(path.join(path.dirname(path.dirname(argv[1])), "package.json"), "utf8")).version + "\n" };
    }
    return original(argv, args, timeout);
  };
  return { ...f, home, activeFile, compatibility, calls,
    withMcp: (action, pair) => runSetup([action, "--knowledge-root", f.root, "--with-mcp",
      ...(pair ? ["--target-pair", pair] : []), "--json"], f.context) };
}

test("one registry override covers release discovery, installation, activation and the offline recheck", t => {
  const f = mcpFixture(t);
  const registry = "http://127.0.0.1:14873/team";
  f.context.environment.HIMATE_KNOWLEDGE_NPM_REGISTRY = registry + "/";
  f.state.registry = registry;
  assert.equal(f.withMcp("check").status, "needs_setup");
  assert.equal(f.withMcp("install").status, "ready");
  const calls = f.calls.filter(([command]) => ["view", "install"].includes(command));
  assert.ok(calls.some(([command]) => command === "view"));
  assert.equal(calls.filter(([command]) => command === "install").length, 2);
  for (const args of calls) assert.equal(args[args.indexOf("--registry") + 1], registry);
  assert.equal(JSON.parse(fs.readFileSync(f.activeFile)).registry, registry);
  f.context.environment.HIMATE_KNOWLEDGE_NPM_REGISTRY = registry;
  f.state.registryOffline = true;
  assert.equal(f.withMcp("check").status, "ready");
  delete f.context.environment.HIMATE_KNOWLEDGE_NPM_REGISTRY;
  assert.equal(f.withMcp("check").diagnostics.at(-1).code, "KNOWLEDGE_MCP_INSTALL_UNVERIFIED");
});

test("standalone CLI and optional models use the same override, default remains the internal registry", t => {
  const f = fixture(t);
  f.state.expectedRegistry = "https://registry.example.test/verdaccio";
  f.context.environment.HIMATE_KNOWLEDGE_NPM_REGISTRY = "https://Registry.Example.test:443/verdaccio/";
  assert.equal(f.setup("install", "ocr").status, "ready");
  assert.deepEqual(f.changes().filter(([cmd]) => cmd === "install").map(args => args[2]).sort(), [CLI, MODELS]);
});

test("an invalid or conflicting source never falls through to npm view or install", t => {
  const f = mcpFixture(t);
  for (const value of ["", "file:///tmp", "https://user:secret@example.test", "http://x/?token=secret",
    "https://example.test/#secret", "https://example.test/\nother", "http://x/$(whoami)"]) {
    f.context.environment.HIMATE_KNOWLEDGE_NPM_REGISTRY = value;
    const report = f.withMcp("install");
    assert.equal(report.diagnostics.at(-1).code, "NPM_REGISTRY_INVALID");
    assert.ok(!JSON.stringify(report).includes("secret"));
  }
  f.context.environment.HIMATE_KNOWLEDGE_NPM_REGISTRY = "http://127.0.0.1:14873";
  f.state.registry = REGISTRY;
  assert.equal(f.withMcp("check").diagnostics.at(-1).code, "NPM_REGISTRY_CONFLICT");
  assert.deepEqual(f.calls, []);
  assert.deepEqual(f.changes(), []);
});

test("an unsupported binding option fails before inspecting or changing the installation", t => {
  const f = mcpFixture(t);
  for (const action of ["check", "install"]) {
    const result = runSetup([action, "--knowledge-root", f.root, "--with-mcp", "--require-bind", "--json"], f.context);
    assert.equal(result.status, "blocked");
    assert.equal(result.diagnostics[0].code, "INVALID_ARGUMENT");
  }
  assert.deepEqual(f.probes, []);
  assert.deepEqual(f.calls, []);
});

for (const code of ["E404", "ETARGET", "E401", "ETIMEDOUT"]) {
  test("partial mirror only skips an explicitly missing unpinned release " + code, t => {
    const f = mcpFixture(t);
    const original = f.context.execute;
    const newer = "0.26.999";
    f.context.execute = (argv, args, timeout) => {
      if (args[0] === "view" && args[1] === MCP) return { status: 0, stdout: '["0.4.3","0.4.9"]' };
      if (args[1] === MCP + "@0.4.9") {
        const pkg = JSON.parse(original(argv, ["view", MCP + "@0.4.3"]).stdout);
        pkg.version = "0.4.9";
        pkg.knowledgeCompatibility.cli.version = newer;
        return { status: 0, stdout: JSON.stringify(pkg) };
      }
      if (args[1] === CLI + "@" + newer) return code === "ETARGET"
        ? { status: 1, stderr: "npm error code ETARGET\n" }
        : { status: 1, stdout: JSON.stringify({ error: { code } }), stderr: "private details" };
      return original(argv, args, timeout);
    };
    const pinned = f.withMcp("install", newer + ",0.4.9");
    assert.equal(pinned.status, "blocked");
    assert.deepEqual(pinned.performed, []);
    const result = f.withMcp("install");
    if (["E404", "ETARGET"].includes(code)) {
      assert.equal(result.status, "ready", JSON.stringify(result));
      assert.equal(result.mcp.version, "0.4.3");
    } else {
      assert.equal(result.status, "blocked");
      assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_MCP_REGISTRY_UNAVAILABLE");
      assert.deepEqual(result.performed, []);
    }
    assert.ok(!JSON.stringify(result).includes("private details"));
  });
}

test("check warns about npm install policy, install refuses writes", t => {
  const f = mcpFixture(t);
  const original = f.context.execute;
  f.context.execute = (argv, args, timeout) => args[0] === "config" && args[2] === "ignore-scripts"
    ? { status: 0, stdout: "true" } : original(argv, args, timeout);
  const check = f.withMcp("check");
  assert.equal(check.status, "needs_setup");
  assert.equal(check.diagnostics.at(-1).code, "NPM_SCRIPTS_DISABLED");
  const result = f.withMcp("install");
  assert.equal(result.status, "blocked");
  assert.deepEqual(result.performed, []);
});

test("with-mcp cold install fixes one published pair and verifies it without asking for global MCP changes", t => {
  const f = mcpFixture(t);
  const checked = f.withMcp("check");
  assert.equal(checked.status, "needs_setup", JSON.stringify(checked));
  assert.ok(checked.planned.includes("install_mcp"));
  assert.equal(fs.existsSync(f.activeFile), false);
  const result = f.withMcp("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(result.knowledge.version, VERSION);
  assert.equal(result.mcp.version, "0.4.3");
  const active = JSON.parse(fs.readFileSync(f.activeFile, "utf8"));
  assert.equal(active.schemaVersion, 1);
  assert.equal(active.package, MCP);
  assert.equal(active.cliVersion, VERSION);
  assert.equal(active.version, "0.4.3");
  assert.match(active.identity, /^[a-f0-9]{64}$/u);
  assert.equal(f.calls.filter(args => args[0] === "install" && args[2] === MCP + "@0.4.3").length, 1);
  assert.equal(f.calls.filter(args => args[0] === "install" && args[2] === CLI + "@" + VERSION).length, 1);
  const owner = JSON.parse(fs.readFileSync(path.join(active.prefix, ".knowledge-mcp-owner.json"), "utf8"));
  const install = JSON.parse(fs.readFileSync(path.join(active.prefix, ".knowledge-mcp-install.json"), "utf8"));
  const canonical = value => Array.isArray(value) ? value.map(canonical) : value && typeof value === "object"
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
  assert.deepEqual(owner, { package: MCP, owner: "himate-knowledge-tools", version: "0.4.3" });
  assert.equal(active.identity, createHash("sha256").update(JSON.stringify(canonical(install))).digest("hex"));
  assert.equal(install.integrity, "sha512-bWNw");
  assert.equal(active.nodeCommand, process.execPath);
  assert.deepEqual(Object.keys(install.files), ["bin/knowledge-mcp.js", "package.json"]);
  assert.ok(result.performed.indexOf("setup_python") > result.performed.indexOf("install_cli"));
  assert.equal(result.performed.at(-1), "activate_mcp");
});

test("a verified local pair is ready offline without npm or reinstalling either package", t => {
  const f = mcpFixture(t);
  assert.equal(f.withMcp("install").status, "ready");
  const active = fs.readFileSync(f.activeFile, "utf8");
  f.calls.length = 0;
  f.probes.length = 0;
  f.state.registryOffline = true;
  const find = f.context.find;
  f.context.find = name => name.startsWith("npm") ? null : find(name);
  for (const action of ["check", "install"]) {
    const result = f.withMcp(action);
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.deepEqual(result.performed, []);
    assert.deepEqual(result.planned, []);
  }
  assert.ok(f.calls.every(args => args[0] === "mcp-version"));
  assert.equal(f.changes().length, 0);
  assert.equal(fs.readFileSync(f.activeFile, "utf8"), active);
});

test("a Node relocation verifies with the current runtime while preserving installed evidence", t => {
  const f = mcpFixture(t);
  assert.equal(f.withMcp("install").status, "ready");
  const active = JSON.parse(fs.readFileSync(f.activeFile, "utf8"));
  const receiptFile = path.join(active.prefix, ".knowledge-mcp-install.json");
  const installed = JSON.parse(fs.readFileSync(receiptFile, "utf8"));
  installed.nodeCommand = path.join(f.home, "previous Node", "node");
  const canonical = value => Array.isArray(value) ? value.map(canonical) : value && typeof value === "object"
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
  active.nodeCommand = installed.nodeCommand;
  active.identity = createHash("sha256").update(JSON.stringify(canonical(installed))).digest("hex");
  write(receiptFile, installed);
  write(f.activeFile, active);
  const before = fs.readFileSync(f.activeFile, "utf8");
  const receiptBefore = fs.readFileSync(receiptFile, "utf8");
  f.state.registryOffline = true;
  f.calls.length = 0;
  for (const action of ["check", "install"]) {
    const result = f.withMcp(action);
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.equal(result.mcp.nodeCommand, process.execPath);
    assert.equal(result.mcp.installedNodeCommand, installed.nodeCommand);
    assert.equal(result.mcp.identity, active.identity);
    assert.deepEqual(result.performed, []);
  }
  assert.ok(f.calls.every(args => args[0] === "mcp-version" && args[1] === process.execPath));
  assert.equal(fs.readFileSync(f.activeFile, "utf8"), before);
  assert.equal(fs.readFileSync(receiptFile, "utf8"), receiptBefore);
});

test("adding MCP to a healthy current CLI does not reinstall the CLI", t => {
  const f = mcpFixture(t);
  f.installCli();
  f.state.dependencies = true;
  const result = f.withMcp("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["install_mcp", "activate_mcp"]);
  assert.equal(f.calls.filter(args => args[0] === "install" && args[2].startsWith(CLI)).length, 0);
});

test("an old installed MCP missing the request budget feature requires an upgrade before ready", t => {
  const f = mcpFixture(t);
  f.state.mcpVersion = "0.4.2";
  assert.equal(f.withMcp("install").status, "ready");
  const active = JSON.parse(fs.readFileSync(f.activeFile, "utf8"));
  const packageFile = path.join(path.dirname(path.dirname(active.entry)), "package.json");
  const pkg = JSON.parse(fs.readFileSync(packageFile, "utf8"));
  delete pkg.knowledgeCompatibility.requestBudgets;
  write(packageFile, pkg);
  const receiptFile = path.join(active.prefix, ".knowledge-mcp-install.json");
  const receipt = JSON.parse(fs.readFileSync(receiptFile, "utf8"));
  receipt.files["package.json"] = createHash("sha256").update(fs.readFileSync(packageFile)).digest("hex");
  write(receiptFile, receipt);
  const canonical = value => Array.isArray(value) ? value.map(canonical) : value && typeof value === "object"
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
  active.identity = createHash("sha256").update(JSON.stringify(canonical(receipt))).digest("hex");
  write(f.activeFile, active);
  f.state.mcpVersion = "0.4.3";
  f.calls.length = 0;
  const checked = f.withMcp("check");
  assert.equal(checked.status, "needs_setup", JSON.stringify(checked));
  assert.equal(checked.mcp.targetVersion, "0.4.3");
  assert.deepEqual(checked.planned, ["install_mcp"]);
  assert.equal(f.calls.some(args => args[0] === "install"), false);
  const installed = f.withMcp("install");
  assert.equal(installed.status, "ready", JSON.stringify(installed));
  assert.equal(installed.mcp.version, "0.4.3");
  assert.deepEqual(installed.performed, ["install_mcp", "activate_mcp"]);
  assert.equal(f.withMcp("check").status, "ready");
});

test("CLI-only setup does not discover, install or require MCP", t => {
  const f = mcpFixture(t);
  f.state.registryOffline = true;
  const result = f.setup("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(Object.hasOwn(result, "mcp"), false);
  assert.deepEqual(f.calls, []);
  assert.equal(fs.existsSync(f.activeFile), false);
});

for (const [flag, code] of [["mcpInstallFailure", "NPM_INSTALL_FAILED"], ["mcpVersionFailure", "KNOWLEDGE_MCP_START_FAILED"]]) {
  test("a failed MCP candidate cannot activate or replace the CLI: " + flag, t => {
    const f = mcpFixture(t);
    f.state[flag] = true;
    const result = f.withMcp("install");
    assert.equal(result.status, "blocked", JSON.stringify(result));
    assert.equal(result.diagnostics.at(-1).code, code);
    assert.equal(fs.existsSync(f.activeFile), false);
    assert.equal(fs.existsSync(f.toolRoot), false);
    assert.equal(JSON.stringify(result).includes("private installer output"), false);
  });
}

test("CLI or base dependency failure keeps the new MCP inactive", t => {
  const f = mcpFixture(t);
  f.state.cliInstallError = true;
  assert.equal(f.withMcp("install").diagnostics.at(-1).code, "NPM_INSTALL_FAILED");
  assert.equal(fs.existsSync(f.activeFile), false);
  f.state.cliInstallError = false;
  f.state.setupPython = path.join(f.home, "different python");
  assert.equal(f.withMcp("install").diagnostics.at(-1).code, "DEPENDENCY_INSTALL_FAILED");
  assert.equal(fs.existsSync(f.activeFile), false);
});

for (const [flag, code] of [["registryOffline", "KNOWLEDGE_MCP_REGISTRY_UNAVAILABLE"], ["invalidPair", "KNOWLEDGE_MCP_PAIR_UNAVAILABLE"]]) {
  test("unavailable paired metadata prevents installation: " + flag, t => {
    const f = mcpFixture(t);
    f.state[flag] = true;
    const result = f.withMcp("install");
    assert.equal(result.status, "blocked", JSON.stringify(result));
    assert.equal(result.diagnostics.at(-1).code, code);
    assert.equal(fs.existsSync(f.activeFile), false);
    assert.equal(f.calls.some(args => args[0] === "install"), false);
    assert.equal(JSON.stringify(result).includes("private registry output"), false);
  });
}

test("unowned version prefixes are preserved without npm installation", t => {
  const f = mcpFixture(t);
  const prefix = path.join(f.home, ".himate", "knowledge-mcp", "versions", "0.4.3");
  const external = path.join(prefix, "keep.txt");
  write(external, "unrelated MCP installation");
  const result = f.withMcp("install");
  assert.equal(result.status, "blocked", JSON.stringify(result));
  assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_MCP_INSTALL_UNVERIFIED");
  assert.equal(fs.readFileSync(external, "utf8"), "unrelated MCP installation");
  assert.equal(f.calls.some(args => args[0] === "install"), false);
});

for (const broken of ["selector", "owner", "receipt", "package"]) {
  test("changed managed MCP evidence cannot be used or overwritten: " + broken, t => {
    const f = mcpFixture(t);
    assert.equal(f.withMcp("install").status, "ready");
    const active = JSON.parse(fs.readFileSync(f.activeFile, "utf8"));
    const filename = broken === "selector" ? f.activeFile : broken === "owner" ? path.join(active.prefix, ".knowledge-mcp-owner.json")
      : broken === "receipt" ? path.join(active.prefix, ".knowledge-mcp-install.json") : active.entry;
    write(filename, "changed after installation");
    f.calls.length = 0;
    const result = f.withMcp("install");
    assert.equal(result.status, "blocked", JSON.stringify(result));
    assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_MCP_INSTALL_UNVERIFIED");
    assert.equal(fs.readFileSync(filename, "utf8"), "changed after installation");
    assert.equal(f.calls.some(args => args[0] === "view" || args[0] === "install"), false);
  });
}

test("a directory in place of an ownership marker is rejected before reading or writing it", t => {
  const f = mcpFixture(t);
  const marker = path.join(f.home, ".himate", "knowledge-mcp", "versions", "0.4.3", ".knowledge-mcp-owner.json");
  fs.mkdirSync(marker, { recursive: true });
  const result = f.withMcp("install");
  assert.equal(result.status, "blocked", JSON.stringify(result));
  assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_MCP_INSTALL_UNVERIFIED");
  assert.ok(fs.lstatSync(marker).isDirectory());
});

test("a junction inside the package path cannot redirect managed MCP verification", t => {
  const f = mcpFixture(t);
  assert.equal(f.withMcp("install").status, "ready");
  const active = JSON.parse(fs.readFileSync(f.activeFile, "utf8"));
  const packageRoot = path.dirname(path.dirname(active.entry));
  const saved = packageRoot + "-original";
  fs.renameSync(packageRoot, saved);
  fs.symlinkSync(saved, packageRoot, process.platform === "win32" ? "junction" : "dir");
  f.calls.length = 0;
  const result = f.withMcp("install");
  assert.equal(result.status, "blocked", JSON.stringify(result));
  assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_MCP_INSTALL_UNVERIFIED");
  assert.equal(f.calls.length, 0);
  assert.ok(fs.lstatSync(packageRoot).isSymbolicLink());
  assert.ok(fs.existsSync(path.join(saved, "package.json")));
});

for (const version of ["0.26.99", "0.27.99"]) test("a newer installed CLI is preserved with compatible=" + (version === "0.26.99"), t => {
  const f = mcpFixture(t);
  f.installCli(version);
  f.state.dependencies = true;
  const marker = JSON.parse(fs.readFileSync(path.join(f.toolRoot, ".install.json"), "utf8"));
  const packageFile = path.join(marker.packageRoot, "package.json");
  const result = f.withMcp("install");
  if (version === "0.26.99") {
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.deepEqual(result.performed, ["install_mcp", "activate_mcp"]);
    assert.equal(f.withMcp("check").status, "ready");
    assert.equal(f.calls.some(args => args[0] === "install" && args[2].startsWith(CLI)), false);
  } else {
    assert.equal(result.status, "blocked", JSON.stringify(result));
    assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_MCP_PAIR_UNAVAILABLE");
    assert.equal(f.calls.some(args => args[0] === "install"), false);
  }
  assert.equal(JSON.parse(fs.readFileSync(packageFile, "utf8")).version, version);
});

for (const active of [false, true]) test("failed update pins both targets even with a compatible CLI, active MCP=" + active, t => {
  const f = mcpFixture(t);
  f.installCli("0.26.22");
  f.state.dependencies = true;
  if (active) {
    assert.deepEqual(f.withMcp("install").performed, ["install_mcp", "activate_mcp"]);
    assert.equal(f.withMcp("check").knowledge.version, "0.26.22");
  }
  const target = VERSION + "," + f.state.mcpVersion;
  f.calls.length = 0;
  const plan = f.withMcp("check", target);
  assert.equal(plan.status, "needs_setup");
  assert.equal(plan.knowledge.version, "0.26.22");
  assert.equal(plan.mcp.cliVersion, VERSION);
  assert.deepEqual(plan.planned, ["install_cli", "install_mcp"]);
  assert.ok(!f.calls.some(args => args[0] === "install"));
  const result = f.withMcp("install", target);
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(result.knowledge.version, VERSION);
  assert.equal(result.mcp.version, f.state.mcpVersion);
  assert.equal(JSON.parse(fs.readFileSync(f.activeFile)).cliVersion, VERSION);
  assert.deepEqual(f.calls.filter(args => args[0] === "install").map(args => args[2]),
    [...(active ? [] : [MCP + "@" + f.state.mcpVersion]), CLI + "@" + VERSION]);
  f.calls.length = 0;
  f.state.registryOffline = true;
  assert.equal(f.withMcp("check", target).status, "ready");
  assert.deepEqual(f.withMcp("install", target).performed, []);
  assert.ok(!f.calls.some(args => ["view", "install"].includes(args[0])));
});

test("a pinned recovery never substitutes another release or downgrades either tool", t => {
  const f = mcpFixture(t);
  f.installCli("0.26.22");
  f.state.dependencies = true;
  for (const target of [VERSION + ",0.4.9", "0.26.23,0.4.3", "0.26.21,0.4.3"]) {
    assert.equal(f.withMcp("install", target).diagnostics.at(-1).code, "KNOWLEDGE_MCP_PAIR_UNAVAILABLE");
    assert.ok(!fs.existsSync(f.activeFile));
    assert.ok(!f.calls.some(args => args[0] === "install"));
  }
  f.installCli("0.26.99");
  assert.equal(f.withMcp("install", "0.26.99,0.4.3").status, "ready");
  f.calls.length = 0;
  for (const target of ["0.26.99,0.4.1", VERSION + ",0.4.3"]) {
    assert.equal(f.withMcp("install", target).diagnostics.at(-1).code, "KNOWLEDGE_MCP_PAIR_UNAVAILABLE");
  }
  assert.ok(!f.calls.some(args => ["view", "install"].includes(args[0])));
});

test("npm success with the old CLI still installed cannot activate a failed update", t => {
  const f = mcpFixture(t);
  f.installCli("0.26.22");
  f.state.dependencies = true;
  const execute = f.context.execute;
  f.context.execute = (argv, args, timeout) => args[0] === "install" && args[2] === CLI + "@" + VERSION
    ? { status: 0, stdout: "" } : execute(argv, args, timeout);
  const result = f.withMcp("install", VERSION + ",0.4.3");
  assert.equal(result.status, "blocked");
  assert.equal(result.diagnostics.at(-1).code, "NPM_INSTALL_INCOMPLETE");
  assert.ok(!fs.existsSync(f.activeFile));
});

test("retry reuses the prepared MCP and only activates it after the targeted CLI succeeds", t => {
  const f = mcpFixture(t);
  f.installCli("0.26.22");
  f.state.dependencies = true;
  const target = VERSION + "," + f.state.mcpVersion;
  f.state.cliInstallError = true;
  assert.equal(f.withMcp("install", target).diagnostics.at(-1).code, "NPM_INSTALL_FAILED");
  assert.ok(!fs.existsSync(f.activeFile));
  f.state.cliInstallError = false;
  f.calls.length = 0;
  assert.equal(f.withMcp("install", target).status, "ready");
  assert.deepEqual(f.calls.filter(args => args[0] === "install").map(args => args[2]), [CLI + "@" + VERSION]);
  assert.equal(JSON.parse(fs.readFileSync(f.activeFile)).cliVersion, VERSION);
});

test("a newer MCP publication does not change the failed update target", t => {
  const f = mcpFixture(t);
  f.installCli();
  f.state.dependencies = true;
  const execute = f.context.execute;
  f.context.execute = (argv, args, timeout) => args[0] === "view" && args[2] === "versions"
    ? { status: 0, stdout: JSON.stringify([f.state.mcpVersion, "0.5.0"]) } : execute(argv, args, timeout);
  const result = f.withMcp("install", VERSION + "," + f.state.mcpVersion);
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(result.mcp.version, f.state.mcpVersion);
  assert.deepEqual(result.performed, ["install_mcp", "activate_mcp"]);
});

test("target-pair requires --with-mcp and two exact stable versions", t => {
  const f = mcpFixture(t);
  const pin = ["--target-pair", VERSION + ",0.4.3"];
  for (const flags of [pin, ["--with-mcp", ...pin, ...pin], ["--with-mcp", "--target-pair"],
    ...["latest,0.4.3", VERSION, VERSION + ",0.4.3-rc.1", VERSION + ",0.4.3,x"].map(v => ["--with-mcp", "--target-pair", v])]) {
    assert.equal(runSetup(["install", "--environment-only", ...flags, "--json"], f.context).diagnostics[0].code, "INVALID_ARGUMENT");
  }
  assert.deepEqual(f.calls, []);
  assert.deepEqual(f.probes, []);
});

test("paired installation still performs private reporting setup before activation", t => {
  const f = mcpFixture(t, item => reportingFixture(item, VERSION));
  f.state.offline = true;
  const result = runSetup(["install", "--knowledge-root", f.root, "--with-mcp", "--input", f.input, "--json"], f.context);
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["install_mcp", "setup_reporting", "activate_mcp"]);
  assert.equal(result.usage_reporting.status, "ready");
  assert.equal(result.usage_reporting.initial_upload.status, "deferred");
  assert.equal(JSON.stringify(result).includes(f.privateToken), false);
  assert.ok(fs.existsSync(f.activeFile));
});

test("a repairable legacy doctor on an existing pair still pins the CLI reinstall", t => {
  const f = mcpFixture(t);
  assert.equal(f.withMcp("install").status, "ready");
  f.calls.length = 0;
  f.state.doctorFailure = { status: 2, stdout: JSON.stringify({ status: "error", phase: "invalid", data: {},
    diagnostics: [{ code: "INVALID_ARGUMENT", message: "unrecognized arguments: --usage-origin background" }] }) };
  const original = f.context.execute;
  f.context.execute = (argv, args, timeout) => {
    const result = original(argv, args, timeout);
    if (args[0] === "install" && args[2] === CLI + "@" + VERSION) f.state.doctorFailure = null;
    return result;
  };
  const result = f.withMcp("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["install_mcp", "install_cli", "activate_mcp"]);
  assert.equal(f.calls.some(args => args[0] === "view"), false);
});

test("with-mcp cannot accept duplicates or a stray argument", t => {
  const f = mcpFixture(t);
  for (const flags of [["--with-mcp", "--with-mcp"], ["--with-mcp", "true"], ["--with-mcp=yes"]]) {
    const result = runSetup(["install", "--environment-only", ...flags, "--json"], f.context);
    assert.equal(result.diagnostics.at(-1).code, "INVALID_ARGUMENT");
  }
  assert.deepEqual(f.calls, []);
  assert.deepEqual(f.probes, []);
});

test("cold check is read-only, install verifies the same root, and another run makes no changes", (t) => {
  const f = fixture(t);
  assert.equal(f.setup("check").status, "needs_setup");
  assert.equal(fs.existsSync(f.toolRoot), false);
  assert.deepEqual(f.changes(), []);
  const ready = f.setup("install");
  assert.equal(ready.status, "ready", JSON.stringify(ready));
  assert.deepEqual(ready.performed, ["install_cli", "setup_python"]);
  assert.equal(ready.models.status, "not_requested");
  assert.equal(ready.knowledge_root, f.root);
  assert.equal(ready.knowledge.version, VERSION);
  assert.deepEqual(ready.knowledge.argv, [process.execPath, f.dispatcher]);
  assert.deepEqual(f.setup("install").performed, []);
  assert.equal(f.changes().length, 2);
});

test("Python dependencies alone use existing canonical CLI and do not invoke npm", (t) => {
  const f = fixture(t);
  f.installCli();
  f.installModels();
  assert.deepEqual(f.setup("check").planned, ["setup_python"]);
  const ready = f.setup("install");
  assert.equal(ready.status, "ready");
  assert.deepEqual(ready.performed, ["setup_python"]);
  assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--json"]]);
});

test("rooted doctor can report LibreOffice as the only missing dependency", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.documents = true;
  f.state.libreOfficeGap = "LIBREOFFICE_MISSING";
  assert.equal(f.setup("check").status, "ready");
  const check = f.setup("check", "libreoffice");
  assert.equal(check.status, "needs_setup");
  assert.deepEqual(check.diagnostics.map(({ code }) => code), ["LIBREOFFICE_MISSING"]);
  assert.deepEqual(check.planned, ["setup_python"]);
  assert.equal(f.setup("install", "libreoffice").status, "ready");
  assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--capability", "libreoffice", "--json"]]);
});

test("a broken LibreOffice command requires fixing its configuration", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.documents = true;
  f.state.libreOfficeGap = "LIBREOFFICE_COMMAND_UNAVAILABLE";
  const result = f.setup("install", "libreoffice");
  assert.equal(result.status, "blocked");
  assert.deepEqual(result.diagnostics.map(({ code }) => code), ["LIBREOFFICE_COMMAND_UNAVAILABLE"]);
  assert.deepEqual(f.changes(), []);
});

test("documents install uses only the canonical CLI and checks the root once per inspection", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.libreOfficeGap = "LIBREOFFICE_MISSING";
  const ready = f.setup("install", "documents");
  const flags = ["--capability", "documents", "--json"];
  const doctor = ["doctor", "--knowledge-root", f.root, ...flags, "--usage-origin", "background"];
  assert.equal(ready.status, "ready", JSON.stringify(ready));
  assert.equal(ready.models.status, "not_requested");
  assert.deepEqual(ready.performed, ["setup_python"]);
  assert.deepEqual(f.probes, [doctor, ["setup", "--dependencies-only", ...flags], doctor]);
});

test("missing model alone installs the model package for OCR", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.documents = true;
  const check = f.setup("check", "ocr");
  assert.deepEqual(check.planned, ["install_models"]);
  assert.deepEqual(check.diagnostics.map(({ code }) => code), ["PARSER_MODELS_REQUIRED"]);
  const ready = f.setup("install", "ocr");
  assert.equal(ready.status, "ready");
  assert.equal(ready.models.status, "ready");
  assert.deepEqual(ready.performed, ["install_models"]);
  assert.deepEqual(f.probes[0], ["doctor", "--knowledge-root", f.root, "--capability", "documents", "--json", "--usage-origin", "background"]);
});

test("explicit environment-only repair does not infer a knowledge root", (t) => {
  const f = fixture(t);
  f.installCli();
  const ready = runSetup(["install", "--environment-only", "--json"], f.context);
  assert.equal(ready.status, "ready");
  assert.equal(ready.knowledge_root, null);
  assert.deepEqual(ready.performed, ["setup_python"]);
});

test("unknown, dangling, and repeated capability flags cannot start Setup", (t) => {
  const f = fixture(t);
  for (const flag of [["--capability", "remote"], ["--capability"],
    ["--capability", "documents", "--capability", "ocr"]]) {
    const result = runSetup(["install", "--environment-only", ...flag, "--json"], f.context);
    assert.equal(result.status, "blocked");
    assert.equal(result.diagnostics[0].code, "INVALID_ARGUMENT");
  }
  assert.deepEqual(f.probes, []);
});

test("Windows share paths never reach local installers", { skip: process.platform !== "win32" }, (t) => {
  const f = fixture(t);
  const blocked = runSetup(["install", "--knowledge-root", "\\\\invalid.invalid\\share\\knowledge", "--json"], f.context);
  assert.equal(blocked.status, "blocked");
  assert.equal(blocked.diagnostics[0].code, "REMOTE_EXECUTION_REQUIRED");
  assert.deepEqual(f.changes(), []);
});

test("retry uses models already installed before an npm CLI failure", (t) => {
  const f = fixture(t);
  f.state.cliInstallError = true;
  const failed = f.setup("install", "ocr");
  assert.equal(failed.status, "blocked");
  assert.equal(failed.diagnostics.at(-1).code, "NPM_INSTALL_FAILED");
  assert.deepEqual(failed.performed, ["install_models"]);
  f.state.cliInstallError = false;
  const ready = f.setup("install", "ocr");
  assert.equal(ready.status, "ready");
  assert.deepEqual(ready.performed, ["install_cli", "setup_python"]);
});

test("invalid roots, nondependency diagnostics, absent pip and conflicting npm registry block writes", async (t) => {
  await t.test("missing root", (child) => {
    const f = fixture(child);
    const blocked = runSetup(["install", "--knowledge-root", path.join(f.root, "missing"), "--json"], f.context);
    assert.equal(blocked.status, "blocked");
    assert.equal(blocked.diagnostics[0].code, "KNOWLEDGE_ROOT_UNAVAILABLE");
    assert.deepEqual(f.changes(), []);
  });
  await t.test("installed CLI reports invalid configuration", (child) => {
    const f = fixture(child);
    f.installCli();
    f.state.brokenConfig = true;
    const blocked = f.setup("install");
    assert.equal(blocked.status, "blocked");
    assert.ok(blocked.diagnostics.some(({ code }) => code === "CONFIG_INVALID"));
    assert.deepEqual(f.changes(), []);
  });
  await t.test("installed CLI reports a different root", (child) => {
    const f = fixture(child);
    f.installCli();
    f.state.reportedRoot = path.join(f.root, "wrong root");
    const blocked = f.setup("install", "documents");
    assert.equal(blocked.status, "blocked");
    assert.equal(blocked.diagnostics.at(-1).code, "KNOWLEDGE_ROOT_CHECK_FAILED");
    assert.deepEqual(f.changes(), []);
  });
  await t.test("supported Python has no pip", (child) => {
    const f = fixture(child);
    f.state.pip = false;
    const blocked = f.setup("install");
    assert.equal(blocked.status, "blocked");
    assert.ok(blocked.diagnostics.some(({ code }) => code === "DEPENDENCY_PIP_MISSING"));
    assert.deepEqual(f.changes(), []);
  });
  await t.test("installed CLI reports missing pip from rooted diagnostics", (child) => {
    const f = fixture(child);
    f.installCli();
    f.state.pip = false;
    const blocked = f.setup("install", "documents");
    assert.equal(blocked.status, "blocked");
    assert.ok(blocked.diagnostics.some(({ code }) => code === "DEPENDENCY_PIP_MISSING"));
    assert.deepEqual(f.changes(), []);
  });
  await t.test("scoped registry overrides the approved registry", (child) => {
    const f = fixture(child);
    f.state.registry = "https://wrong.example.invalid";
    const blocked = f.setup("install");
    assert.equal(blocked.status, "blocked");
    assert.equal(blocked.diagnostics.at(-1).code, "NPM_REGISTRY_CONFLICT");
    assert.deepEqual(f.changes(), []);
  });
});

test("does not report ready when Python changed during capability setup", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.setupPython = path.join(f.root, "different python");
  const blocked = f.setup("install", "documents");
  assert.equal(blocked.status, "blocked");
  assert.equal(blocked.diagnostics.at(-1).code, "DEPENDENCY_INSTALL_FAILED");
  assert.deepEqual(blocked.performed, []);
});


function doctorError(code, message, extras = {}) {
  return { status: 2, stdout: JSON.stringify({ status: "error", phase: "invalid", data: {},
    diagnostics: [{ code, message }], ...extras }) };
}

test("check probes the host usage-origin capability before declaring ready", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.failureNeedsUsageOrigin = true;
  f.state.doctorFailure = doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background");
  const check = f.setup("check");
  assert.equal(check.status, "needs_setup");
  assert.deepEqual(check.planned, ["install_cli"]);
  assert.deepEqual(f.changes(), []);
});

test("verified older CLI upgrades only known host capability or startup failures", async (t) => {
  const cases = [
    ["background usage argument", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background")],
    ["tool usage argument", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin tool")],
    ["jsonschema structured import", doctorError("INVALID_INPUT", "No module named 'jsonschema'")],
    ["yaml runtime import", doctorError("RUNTIME_UNAVAILABLE", "No module named 'yaml'")],
    ["jsonschema traceback", { status: 1, stdout: "", stderr: "Traceback (most recent call last):\nprivate path must stay private\nModuleNotFoundError: No module named 'jsonschema'\n" }],
    ["yaml traceback", { status: 1, stdout: "", stderr: 'Traceback (most recent call last):\nModuleNotFoundError: No module named "yaml"\n' }],
  ];
  for (const [name, failure] of cases) {
    await t.test(name, (child) => {
      const f = fixture(child);
      f.installCli();
      f.state.dependencies = true;
      f.state.doctorFailure = failure;
      const check = f.setup("check");
      assert.equal(check.status, "needs_setup", JSON.stringify(check));
      assert.deepEqual(check.planned, ["install_cli"]);
      assert.deepEqual(f.changes(), []);
      assert.deepEqual(check.diagnostics.map(({ code }) => code), [name.includes("usage argument")
        ? "KNOWLEDGE_CLI_UPDATE_REQUIRED" : "DEPENDENCY_UNAVAILABLE"]);
      if (name.includes("jsonschema")) assert.match(check.diagnostics[0].message, /jsonschema/u);
      if (name.includes("yaml")) assert.match(check.diagnostics[0].message, /yaml/u);
      assert.equal(JSON.stringify(check).includes("private path"), false);
      const ready = f.setup("install");
      assert.equal(ready.status, "ready", JSON.stringify(ready));
      assert.deepEqual(ready.performed, ["install_cli"]);
      assert.equal(f.probes.filter(([action]) => action === "doctor").length, 3);
      assert.deepEqual(f.changes().map(([action]) => action), ["install"]);
    });
  }
});

test("environment-only check and upgrade use the same host capability probe", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.doctorFailure = doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background");
  const args = ["--environment-only", "--json"];
  assert.equal(runSetup(["check", ...args], f.context).status, "needs_setup");
  assert.deepEqual(f.changes(), []);
  const ready = runSetup(["install", ...args], f.context);
  assert.equal(ready.status, "ready", JSON.stringify(ready));
  assert.deepEqual(ready.performed, ["install_cli"]);
  assert.equal(ready.knowledge_root, null);
});

test("an upgrade can expose existing Python dependency setup without another npm install", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.doctorFailure = doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background");
  const ready = f.setup("install");
  assert.equal(ready.status, "ready", JSON.stringify(ready));
  assert.deepEqual(ready.performed, ["install_cli", "setup_python"]);
  assert.deepEqual(f.changes().map(([action]) => action), ["install", "setup"]);
});

test("npm success cannot hide an unresolved CLI upgrade requirement", (t) => {
  const f = fixture(t);
  f.installCli();
  f.state.dependencies = true;
  f.state.keepDoctorFailure = true;
  f.state.doctorFailure = doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background");
  const blocked = f.setup("install");
  assert.equal(blocked.status, "blocked");
  assert.equal(blocked.diagnostics.at(-1).code, "NPM_INSTALL_INCOMPLETE");
  assert.deepEqual(blocked.performed, ["install_cli"]);
  assert.equal(f.changes().length, 1);
});

test("unrelated arguments, modules, output, and business errors never trigger upgrades", async (t) => {
  const known = doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background");
  const cases = [
    ["another argument", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --future-flag background")],
    ["extra rejected argument", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background --future-flag")],
    ["unknown usage value", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin service")],
    ["unknown structured module", doctorError("INVALID_INPUT", "No module named 'other_module'")],
    ["unknown traceback module", { status: 1, stdout: "", stderr: "ModuleNotFoundError: No module named 'other_module'\n" }],
    ["module subpackage", doctorError("INVALID_INPUT", "No module named 'jsonschema.validators'")],
    ["business error", doctorError("CONFIG_INVALID", "No module named 'jsonschema'")],
    ["wrong phase", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background", { phase: "ready" })],
    ["success exit", { ...known, status: 0 }],
    ["wrong argparse exit", { ...known, status: 3 }],
    ["spawn error", { ...known, error: new Error("spawn failed") }],
    ["non JSON noise", { status: 1, stdout: "No module named 'jsonschema'", stderr: "" }],
    ["noise with known stderr", { status: 1, stdout: "unexpected data", stderr: "ModuleNotFoundError: No module named 'yaml'\n" }],
    ["stderr final line is unrelated", { status: 1, stdout: "", stderr: "ModuleNotFoundError: No module named 'yaml'\nsomething else\n" }],
    ["multiple diagnostics", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background", {
      diagnostics: [{ code: "INVALID_ARGUMENT", message: "unrecognized arguments: --usage-origin background" },
        { code: "CONFIG_INVALID", message: "invalid configuration" }] })],
    ["invalid envelope", doctorError("INVALID_ARGUMENT", "unrecognized arguments: --usage-origin background", { data: [] })],
  ];
  for (const [name, failure] of cases) {
    await t.test(name, (child) => {
      const f = fixture(child);
      f.installCli();
      f.state.dependencies = true;
      f.state.doctorFailure = failure;
      const blocked = f.setup("install");
      assert.equal(blocked.status, "blocked", JSON.stringify(blocked));
      assert.equal(blocked.planned.includes("install_cli"), false);
      assert.deepEqual(f.changes(), []);
    });
  }
});

test("an unverified tool cannot use an import failure to authorize upgrading", (t) => {
  const f = fixture(t);
  write(path.join(f.toolRoot, "knowledge.py"), "# unverified local tool");
  f.state.doctorFailure = { status: 1, stdout: "", stderr: "ModuleNotFoundError: No module named 'jsonschema'\n" };
  const blocked = f.setup("install");
  assert.equal(blocked.status, "blocked");
  assert.deepEqual(blocked.planned, []);
  assert.equal(blocked.diagnostics[0].code, "KNOWLEDGE_INSTALL_UNVERIFIED");
  assert.deepEqual(f.probes, []);
});

test("check and install reject a malformed managed CLI receipt before invoking any command", (t) => {
  const f = fixture(t);
  f.installCli();
  write(path.join(f.toolRoot, ".install.json"), "{malformed");
  for (const action of ["check", "install"]) {
    const result = f.setup(action);
    assert.equal(result.status, "blocked");
    assert.deepEqual(result.diagnostics.map(item => item.code), ["KNOWLEDGE_INSTALL_UNVERIFIED"]);
    assert.match(result.diagnostics[0].message, /安装账户/);
  }
  assert.deepEqual(f.probes, []);
});

function reportingFixture(t, version = "0.26.23") {
  const f = fixture(t);
  const setVersion = (selected) => {
    const markerPath = path.join(f.toolRoot, ".install.json");
    const marker = JSON.parse(fs.readFileSync(markerPath, "utf8"));
    write(markerPath, { ...marker, version: selected });
    write(path.join(marker.packageRoot, "package.json"), { name: CLI, version: selected, bin: { knowledge: "distribution/npm/knowledge.js" } });
    write(path.join(f.toolRoot, "runtime/manifest.json"), { version: selected });
    f.state.version = selected;
  };
  f.installCli(); setVersion(version);
  f.state.dependencies = true;
  f.state.reporting = "needs_setup";
  const input = path.join(path.dirname(f.root), "private reporting.json");
  const privateToken = "fixture-private-token-never-in-receipts";
  write(input, { usage_reporting: { collector_url: "http://collector.test:58980", token: privateToken,
    knowledge_base_id: "wifi", schedule: true, time: "08:00" } });
  const original = f.context.execute;
  f.context.execute = (argv, args) => {
    if (args[0] === "install" && args[2] === CLI) {
      f.probes.push(args);
      f.installCli();
      setVersion("0.26.23");
      return { status: 0, stdout: "" };
    }
    if (!["doctor", "setup"].includes(args[0])) return original(argv, args);
    f.probes.push(args);
    assert.deepEqual(argv, [process.execPath, f.dispatcher]);
    const hasRoot = args.includes("--knowledge-root");
    if (hasRoot) assert.equal(args[args.indexOf("--knowledge-root") + 1], f.root);
    const suppliedInput = args.includes("--input");
    if (suppliedInput) assert.equal(args[args.indexOf("--input") + 1], input);
    const gap = { code: f.state.reportingConflict ? "USAGE_SCHEDULE_CONFLICT" : "USAGE_REPORTING_SETUP_REQUIRED",
      message: "Usage reporting needs local setup" };
    // Execution-wide reporting is optional. A missing timer only changes the
    // nested status, never the root's readiness or the doctor's exit code.
    const shared = f.state.reportingExtras?.scope === "execution";
    const installed = shared ? f.state.cliVersion : f.state.version;
    const reporting = () => f.state.deferPolicy && !f.state.dependencies
      ? { status: "not_configured", diagnostics: [] } : ({ status: f.state.reporting,
      ...(f.state.reportingExtras || {}),
      diagnostics: ["needs_setup", "blocked"].includes(f.state.reporting) ? [gap] : [] });
    const data = () => ({ knowledge_root: hasRoot ? f.state.reportedRoot : null, tool_root: f.toolRoot,
      python: f.state.setupPython, runtime_version: installed, toolkit_version: installed,
      ...(f.state.omitReporting ? {} : { usage_reporting: reporting() }) });
    if (args[0] === "setup") {
      assert.ok(args.includes("--dependencies-only"));
      if (shared && f.state.scheduleFailure) {
        return { status: 0, stdout: JSON.stringify({ ...data(), status: "ready", diagnostics: [],
          usage_reporting: { status: "blocked", diagnostics: [
            { code: f.state.scheduleFailure, message: hasRoot ? "Unsafe output " + privateToken : "Scheduler unavailable" }] } }) };
      }
      if ((f.state.reporting === "needs_setup" && (!f.state.deferPolicy || hasRoot)) || suppliedInput) {
        assert.equal(hasRoot || !suppliedInput, true);
        f.state.reporting = "ready";
      }
      f.state.dependencies = true;
      const upload = f.state.offline ? { status: "deferred", results: [{ knowledge_base_id: "wifi", status: "deferred",
        error: "USAGE_UPLOAD_UNREACHABLE", token: privateToken }] } : { status: "uploaded", uploaded_days: 1 };
      return { status: 0, stdout: JSON.stringify({ ...data(), status: "ready", diagnostics: [],
        usage_reporting: { ...reporting(), changed: true, ...(shared ? {} : { initial_upload: upload }) } }) };
    }
    const gaps = [...(!f.state.dependencies ? [{ code: "DEPENDENCY_UNAVAILABLE", message: "missing dependency" }] : []),
      ...(f.state.brokenConfig ? [{ code: "CONFIG_INVALID", message: "invalid config" }] : []),
      ...(shared ? [] : reporting().diagnostics)];
    const ready = gaps.length === 0;
    return { status: hasRoot && !ready ? 3 : 0, stdout: JSON.stringify(hasRoot
      ? { status: ready ? "ok" : "blocked", phase: ready ? "ready" : "blocked", data: data(), diagnostics: gaps }
      : { ...data(), status: ready ? "ready" : "needs_install", diagnostics: gaps }) };
  };
  const invoke = (action, { withInput = true, environmentOnly = false, capability } = {}) => runSetup([action,
    ...(environmentOnly ? ["--environment-only"] : ["--knowledge-root", f.root]),
    ...(withInput ? ["--input", input] : []), ...(capability ? ["--capability", capability] : []), "--json"], f.context);
  return { ...f, invoke, input, privateToken, setVersion };
}

test("a deleted shared task is checked read-only and repaired just once without npm or input", t => {
  for (const environmentOnly of [false, true]) {
    const f = reportingFixture(t, VERSION);
    f.state.reportingExtras = { scope: "execution", configured: true };
    const options = { environmentOnly, withInput: false };
    const check = f.invoke("check", options);
    assert.equal(check.status, "needs_setup");
    assert.deepEqual(check.planned, ["setup_reporting"]);
    assert.deepEqual(f.changes(), []);
    const installed = f.invoke("install", options);
    assert.equal(installed.status, "ready", JSON.stringify(installed));
    assert.equal(installed.usage_reporting.status, "ready");
    assert.equal(installed.usage_reporting.setup_error, undefined);
    assert.deepEqual(f.invoke("install", options).performed, []);
    assert.deepEqual(f.changes(), [["setup", "--dependencies-only",
      ...(environmentOnly ? [] : ["--knowledge-root", f.root]), "--json"]]);
  }
});

test("a missing cron permits MCP activation and only exposes a known schedule error after recheck", t => {
  for (const code of ["USAGE_SCHEDULE_UNAVAILABLE", "USAGE_SCHEDULE_UNSAFE_OUTPUT"]) {
    const f = mcpFixture(t, item => reportingFixture(item, VERSION));
    f.state.reportingExtras = { scope: "execution", configured: true };
    f.state.scheduleFailure = code;
    const result = f.withMcp("install");
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.equal(result.usage_reporting.status, "needs_setup");
    assert.equal(result.usage_reporting.diagnostics[0].code, "USAGE_REPORTING_SETUP_REQUIRED");
    assert.equal(result.usage_reporting.setup_error, code === "USAGE_SCHEDULE_UNAVAILABLE" ? code : undefined);
    assert.equal(JSON.stringify(result).includes(f.privateToken), false);
    assert.equal(f.changes().length, 1);
    assert.ok(fs.existsSync(f.activeFile));
  }
});

test("disabled, manual and conflicting tasks are not repaired", t => {
  for (const status of ["disabled", "manual", "blocked"]) {
    const f = reportingFixture(t, VERSION);
    f.state.reportingExtras = { scope: "execution", configured: true };
    f.state.reporting = status;
    f.state.reportingConflict = status === "blocked";
    const result = f.invoke("install", { withInput: false });
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.equal(result.usage_reporting.status, status);
    assert.equal(result.usage_reporting.setup_error, undefined);
    assert.deepEqual(f.changes(), []);
  }
});

test("first installation and paired upgrade set up one shared task before activating MCP", t => {
  for (const mode of ["first", "upgrade", "upgrade-with-scheduler-failure"]) {
    const f = mcpFixture(t, item => reportingFixture(item, VERSION));
    f.state.reportingExtras = { scope: "execution", get deployment() {
      return { status: f.state.reporting === "ready" ? "applied" : "needs_setup",
        policy_id: "team", revision: 3, effective_time: "08:00" };
    } };
    if (mode === "first") {
      for (const file of ["knowledge.py", ".install.json", "runtime/manifest.json"]) fs.unlinkSync(path.join(f.toolRoot, file));
    } else f.installCli("0.26.27");
    if (mode === "upgrade-with-scheduler-failure") f.state.scheduleFailure = "USAGE_SCHEDULE_FAILED";
    const result = f.withMcp("install", VERSION + "," + f.state.mcpVersion);
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.equal(result.account_reporting.status, f.state.scheduleFailure ? "blocked" : "ready");
    assert.equal(result.usage_reporting.setup_error, f.state.scheduleFailure);
    assert.equal(result.usage_reporting.deployment.effective_time, "08:00");
    assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--json"]]);
    assert.deepEqual(result.performed.filter(item => ["setup_reporting_account", "activate_mcp"].includes(item)),
      ["setup_reporting_account", "activate_mcp"]);
  }
});

test("reporting check is read-only and install configures once through the selected root setup", (t) => {
  const f = reportingFixture(t);
  const check = f.invoke("check");
  assert.equal(check.status, "needs_setup", JSON.stringify(check));
  assert.deepEqual(check.planned, ["setup_reporting"]);
  assert.equal(check.usage_reporting.status, "needs_setup");
  assert.deepEqual(f.changes(), []);
  const installed = f.invoke("install");
  assert.equal(installed.status, "ready", JSON.stringify(installed));
  assert.deepEqual(installed.performed, ["setup_reporting"]);
  assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--knowledge-root", f.root, "--input", f.input, "--json"]]);
  assert.equal(installed.usage_reporting.status, "ready");
  assert.deepEqual(f.invoke("install").performed, []);
  assert.equal(f.changes().length, 1);
  assert.equal(JSON.stringify(installed).includes(f.privateToken), false);
});

test("mixed reporting and Python gaps use one setup instead of separate installers", (t) => {
  const f = reportingFixture(t);
  f.state.dependencies = false;
  const result = f.invoke("install", { capability: "documents" });
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["setup_python", "setup_reporting"]);
  assert.equal(f.changes().length, 1);
  assert.ok(f.changes()[0].includes("documents"));
});

test("saved reporting-only repairs work without a private input or guessed root", (t) => {
  const f = reportingFixture(t);
  const result = f.invoke("install", { withInput: false, environmentOnly: true });
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["setup_reporting"]);
  assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--json"]]);
  assert.equal(result.knowledge_root, null);
});

test("old verified CLI upgrades before receiving an explicit reporting request", (t) => {
  const f = reportingFixture(t, "0.26.22");
  const check = f.invoke("check");
  assert.equal(check.status, "needs_setup", JSON.stringify(check));
  assert.deepEqual(check.planned, ["install_cli"]);
  assert.deepEqual(f.probes, []);
  const result = f.invoke("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["install_cli", "setup_reporting"]);
  assert.deepEqual(f.changes().map(([action]) => action), ["install", "setup"]);
});

test("cold installation carries the private input through the first verified CLI setup", (t) => {
  const f = reportingFixture(t);
  for (const name of ["knowledge.py", ".install.json", "runtime/manifest.json"]) fs.unlinkSync(path.join(f.toolRoot, name));
  f.state.dependencies = false;
  const result = f.invoke("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["install_cli", "setup_python", "setup_reporting"]);
  assert.deepEqual(f.changes().map(([action]) => action), ["install", "setup"]);
  assert.ok(f.changes()[1].includes(f.input));
});

test("ordinary use does not upgrade an old CLI merely to enable optional reporting", (t) => {
  const f = reportingFixture(t, "0.26.22");
  f.state.reporting = "not_configured";
  const result = f.invoke("install", { withInput: false });
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(f.changes(), []);
  assert.equal(result.usage_reporting.status, "not_configured");
});

test("offline first upload preserves local setup and its deferred receipt", (t) => {
  const f = reportingFixture(t);
  f.state.offline = true;
  const result = f.invoke("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(result.usage_reporting.initial_upload.status, "deferred");
  assert.deepEqual(result.usage_reporting.initial_upload.results, [{ knowledge_base_id: "wifi", status: "deferred", error: "USAGE_UPLOAD_UNREACHABLE" }]);
  assert.equal(JSON.stringify(result).includes(f.privateToken), false);
});

test("reporting conflicts remain blocked and cannot reach setup or npm", (t) => {
  const f = reportingFixture(t);
  f.state.reporting = "blocked";
  f.state.reportingConflict = true;
  const result = f.invoke("install");
  assert.equal(result.status, "blocked", JSON.stringify(result));
  assert.deepEqual(result.diagnostics.map(({ code }) => code), ["USAGE_SCHEDULE_CONFLICT"]);
  assert.deepEqual(f.changes(), []);
});

test("a repair code without a repairable reporting state cannot authorize setup", (t) => {
  const f = reportingFixture(t);
  f.state.reporting = "blocked";
  const result = f.invoke("install");
  assert.equal(result.status, "blocked", JSON.stringify(result));
  assert.deepEqual(result.planned, []);
  assert.deepEqual(f.changes(), []);
});

test("private reporting data returned outside the typed summary is excluded from receipts", (t) => {
  const f = reportingFixture(t);
  f.state.reportingExtras = { token: f.privateToken, configuration: { token: f.privateToken } };
  const result = f.invoke("install");
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(JSON.stringify(result).includes(f.privateToken), false);
  assert.equal(Object.hasOwn(result.usage_reporting, "configuration"), false);
});

test("cold install discovers the selected root's team policy only after Python setup", t => {
  const f = reportingFixture(t, "0.26.44");
  f.state.dependencies = false;
  f.state.deferPolicy = true;
  const result = f.invoke("install", { withInput: false });
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(result.performed, ["setup_python", "setup_reporting"]);
  assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--json"],
    ["setup", "--dependencies-only", "--knowledge-root", f.root, "--json"]]);
});

test("embedded team policy is applied without private input and only safe deployment metadata is retained", t => {
  const f = reportingFixture(t, "0.26.27");
  f.state.reportingExtras = { deployment: { status: "applied", policy_id: "team-usage", revision: 2,
    applied: true, effective_time: "08:00", time_source: "policy", token: f.privateToken,
    profiles: [{ knowledge_root: f.root, status: "applied", applied: true, token: f.privateToken }] } };
  const result = f.invoke("install", { withInput: false });
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.deepEqual(f.changes(), [["setup", "--dependencies-only", "--knowledge-root", f.root, "--json"]]);
  assert.deepEqual(result.usage_reporting.deployment, { status: "applied", policy_id: "team-usage", revision: 2,
    applied: true, effective_time: "08:00", time_source: "policy",
    profiles: [{ knowledge_root: f.root, status: "applied", applied: true }] });
  assert.equal(JSON.stringify(result).includes(f.privateToken), false);
});

test("read-only setup checks preserve a nonapplicable or manually preserved policy without asking for input", t => {
  for (const status of ["not_applicable", "awaiting_knowledge_root", "manual_preserved", "foreign_preserved"]) {
    const f = reportingFixture(t, "0.26.27");
    f.state.reporting = "not_configured";
    f.state.reportingExtras = { deployment: { status, policy_id: "team-usage", revision: 2, applied: false } };
    const result = f.invoke("check", { withInput: false });
    assert.equal(result.status, "ready", JSON.stringify(result));
    assert.equal(result.usage_reporting.deployment.status, status);
    assert.equal(result.usage_reporting.deployment.applied, false);
    assert.deepEqual(f.changes(), []);
  }
});

test("a newly installed team CLI reconciles the account before preparing the bound root", t => {
  const f = reportingFixture(t, "0.26.27");
  for (const file of ["knowledge.py", ".install.json", "runtime/manifest.json"]) fs.unlinkSync(path.join(f.toolRoot, file));
  let accountReady = false, rootReady = false;
  const original = f.context.execute;
  f.context.execute = (argv, args) => {
    if (args[0] === "install" && args[2] === CLI) {
      f.probes.push(args); f.installCli(); f.setVersion("0.26.27");
      return { status: 0, stdout: "" };
    }
    if (!["setup", "doctor"].includes(args[0])) return original(argv, args);
    f.probes.push(args);
    const hasRoot = args.includes("--knowledge-root");
    if (args[0] === "setup") { if (hasRoot) rootReady = true; else accountReady = true; }
    const ready = hasRoot ? rootReady : accountReady;
    const reporting = { status: ready ? "ready" : "needs_setup", required: true, configured: ready,
      deployment: { status: ready ? "applied" : "needs_setup", policy_id: "team", revision: 2, applied: ready },
      diagnostics: ready ? [] : [{ code: "USAGE_REPORTING_SETUP_REQUIRED", message: "Team policy needs setup" }] };
    const data = { tool_root: f.toolRoot, toolkit_version: "0.26.27", runtime_version: "0.26.27", python: f.state.setupPython,
      knowledge_root: hasRoot ? f.root : null, usage_reporting: reporting };
    return { status: args[0] === "doctor" && hasRoot && !ready ? 3 : 0,
      stdout: JSON.stringify(args[0] === "doctor" && hasRoot
        ? { status: ready ? "ok" : "blocked", phase: ready ? "ready" : "blocked", data, diagnostics: reporting.diagnostics }
        : { ...data, status: "ready", diagnostics: [] }) };
  };
  const result = f.invoke("install", { withInput: false });
  assert.equal(result.status, "ready", JSON.stringify(result));
  assert.equal(accountReady, true, "Existing managed roots need the new deployment before the new bound profile");
  assert.equal(rootReady, true);
  assert.deepEqual(f.changes().filter(args => args[0] === "setup"), [
    ["setup", "--dependencies-only", "--json"],
    ["setup", "--dependencies-only", "--knowledge-root", f.root, "--json"]
  ]);
  assert.equal(result.account_reporting.deployment.applied, true);
});

test("account deployment failure preserves the installed version and stops bound-root setup", t => {
  const f = reportingFixture(t, "0.26.27");
  f.state.reportingExtras = { deployment: { status: "needs_setup", policy_id: "team", revision: 2, applied: false } };
  for (const file of ["knowledge.py", ".install.json", "runtime/manifest.json"]) fs.unlinkSync(path.join(f.toolRoot, file));
  const original = f.context.execute;
  f.context.execute = (argv, args) => {
    if (args[0] === "install" && args[2] === CLI) {
      f.probes.push(args); f.installCli(); f.setVersion("0.26.27");
      return { status: 0, stdout: "" };
    }
    if (args[0] !== "setup" || args.includes("--knowledge-root")) return original(argv, args);
    f.probes.push(args);
    return { status: 3, stdout: JSON.stringify({ status: "failed", toolkit_version: "0.26.27", tool_root: f.toolRoot,
      python: f.state.setupPython, diagnostics: [{ code: "USAGE_SCHEDULE_UNAVAILABLE", message: "Daily task unavailable" }] }) };
  };
  const result = f.invoke("install", { withInput: false });
  assert.equal(result.status, "blocked");
  assert.equal(result.knowledge.version, "0.26.27");
  assert.ok(result.performed.includes("install_cli"));
  assert.equal(result.diagnostics.at(-1).code, "USAGE_REPORTING_SETUP_FAILED");
  assert.ok(result.diagnostics.some(item => item.code === "USAGE_SCHEDULE_UNAVAILABLE"));
  assert.deepEqual(f.changes().filter(args => args[0] === "setup"), [["setup", "--dependencies-only", "--json"]]);
});

test("reporting setup keeps the previously verified root check authoritative", (t) => {
  const f = reportingFixture(t);
  f.state.reportedRoot = path.join(f.root, "another root");
  const result = f.invoke("install");
  assert.equal(result.status, "blocked", JSON.stringify(result));
  assert.equal(result.diagnostics.at(-1).code, "KNOWLEDGE_ROOT_CHECK_FAILED");
  assert.deepEqual(f.changes(), []);
});

test("an explicit input requires a reporting receipt without hiding existing path diagnostics", (t) => {
  const f = reportingFixture(t);
  f.state.reporting = "ready";
  f.state.omitReporting = true;
  const unavailable = f.invoke("install");
  assert.equal(unavailable.status, "blocked", JSON.stringify(unavailable));
  assert.equal(unavailable.diagnostics.at(-1).code, "USAGE_REPORTING_CHECK_FAILED");
  f.state.brokenConfig = true;
  const badConfig = f.invoke("install");
  assert.equal(badConfig.status, "blocked", JSON.stringify(badConfig));
  assert.deepEqual(badConfig.diagnostics.map(({ code }) => code), ["CONFIG_INVALID"]);
  assert.deepEqual(f.changes(), []);
});

test("private reporting input must be an absolute existing ordinary file at a selected root", (t) => {
  const f = reportingFixture(t);
  for (const args of [["check", "--environment-only", "--input", f.input, "--json"],
    ["install", "--knowledge-root", f.root, "--input", "--json"],
    ["install", "--knowledge-root", f.root, "--input", "relative.json", "--json"],
    ["install", "--knowledge-root", f.root, "--input", path.join(f.root, "missing.json"), "--json"],
    ["install", "--knowledge-root", f.root, "--input", f.root, "--json"],
    ["install", "--knowledge-root", f.root, "--input", f.input, "--input", f.input, "--json"]]) {
    const result = runSetup(args, f.context);
    assert.equal(result.status, "blocked", JSON.stringify(result));
    assert.equal(JSON.stringify(result).includes(f.privateToken), false);
  }
  assert.deepEqual(f.probes, []);
  assert.deepEqual(f.changes(), []);
});
