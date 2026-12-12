'use strict';

// Keep this function self-contained so Setup can embed it for SSH execution.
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

module.exports = { findManagedCli };
