"use strict";

// npm skips lifecycle hooks for `npm publish file.tgz`. Internal archives also
// carry private:true; only the explicit checked-bundle publisher unlocks a copy.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const root = path.resolve(__dirname, "../..");
const policyRef = "runtime/deployment/team-usage-policy.json";
function check() {
  const pkg = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"));
  const policy = path.join(root, policyRef);
  const internal = pkg.knowledgeDistribution;
  if (!fs.existsSync(policy) && !internal) return;
  const deny = () => { throw new Error("Internal knowledge packages must use the checked-bundle publisher."); };
  if (!fs.lstatSync(policy, { throwIfNoEntry: false })?.isFile() || internal?.kind !== "internal") deny();
  const manifest = JSON.parse(fs.readFileSync(path.join(root, "runtime/manifest.json"), "utf8"));
  const digest = createHash("sha256").update(fs.readFileSync(policy)).digest("hex");
  if (manifest.assets?.[policyRef]?.sha256 !== digest || internal.policy_sha256 !== digest
      || !internal.registry || pkg.publishConfig?.registry !== internal.registry
      || pkg.publishConfig?.["@himate:registry"] !== internal.registry
      || process.env.npm_config_registry?.replace(/\/$/u, "") !== internal.registry.replace(/\/$/u, "")
      || process.env.HIMATE_KNOWLEDGE_INTERNAL_PUBLISH !== digest || pkg.private !== false) deny();
}
try { check(); } catch {
  console.error("Internal knowledge packages must use the checked-bundle publisher.");
  process.exitCode = 1;
}
