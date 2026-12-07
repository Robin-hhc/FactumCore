'use strict';

// Pure, self-contained policy. Deployment adapters retain all filesystem,
// ownership and receipt validation before passing candidate metadata here.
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

module.exports = { createInstallationPolicy };
