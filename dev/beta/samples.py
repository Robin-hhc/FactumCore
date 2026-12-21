"""Check the frozen test branch with an installed Linux CLI in a new private workspace."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.request import urlopen
import zipfile

if __package__:
    from . import operations
else:
    import operations

LIBRARY = 'himate/himate-knowledge-wifi-mp'
QOS = 'docs-raw/protocols/ieee80211/ieee-80211-08-1214-02-qos-tutorial.pdf'
QOS_URL = 'https://www.ieee802.org/1/files/public/docs2008/avb-gs-802-11-qos-tutorial-1108.pdf'
QOS_SHA256 = '2d974bcc485a457424259bd4e0a5db39a571f41d6f9cf305c45d6011310f9e49'
QOS_BYTES = 2182020
EXPECTED = {
    '1996': ['ieee1996-scanning-roaming-history'],
    'EDCA': ['ieee80211e-edca-admission-tspec', 'ieee80211e-edca-hcca-access-tradeoffs'],
    'RFC1042': ['rfc1042-llc-snap-ip-arp'],
    'RFC8325': ['rfc8325-diffserv-up-ac-boundaries'],
    'RFC8622': ['rfc8622-lower-effort-phb'],
    'RFC9956': ['rfc9956-wifi-nqb-mapping'],
    'SNAP': ['wifi-snap-encapsulation-static'],
    'WME': ['wifi-wme-tid-ac-mapping-static'],
    'hmac_rx_skb_netif_rpt': ['hi1105-host-rx-netif-delivery'],
}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def extract(archive, target):
    with zipfile.ZipFile(archive) as source:
        commit = source.comment.decode('ascii')
        check(re.fullmatch('[a-f0-9]{40}', commit), 'Use a git archive of the frozen test commit')
        target.mkdir()
        for item in source.infolist():
            parts = item.filename.rstrip('/').split('/')
            check(parts[0] in ('main', 'himate') and '\\' not in item.filename
                  and not set(parts).intersection(('', '.', '..', '.git'))
                  and not stat.S_ISLNK(item.external_attr >> 16), 'Unsafe test archive path')
            if not item.is_dir():
                check(item.filename.startswith(('main/', LIBRARY + '/')), 'Unexpected test archive content')
                source.extract(item, target)
    return commit


def recover_qos(library, offline, download):
    # The sample branch explicitly documents fetching this IEEE tutorial externally.
    target = library / QOS
    if target.exists():
        check(operations.digest(target) == QOS_SHA256, 'Unexpected QoS archive digest')
        return 'archive'
    if offline:
        data = offline.read_bytes()
    elif download:
        with urlopen(QOS_URL, timeout=45) as response:
            data = response.read(QOS_BYTES + 1)
    else:
        raise ValueError('Missing IEEE QoS PDF. Supply --qos-pdf FILE or --download-qos before querying')
    check(len(data) == QOS_BYTES and hashlib.sha256(data).hexdigest() == QOS_SHA256, 'Unexpected IEEE QoS PDF digest')
    with target.open('xb') as output:
        output.write(data)
    return 'offline' if offline else 'download'


def inventory(workspace):
    import yaml
    library = workspace / LIBRARY
    config = yaml.safe_load((library / 'config.yml').read_bytes())
    check((library / config['code_root']).resolve() == workspace / 'main', 'Unexpected code root')
    ledger = yaml.safe_load((library / 'governance/sources.lock.yaml').read_bytes())
    snapshots = {(row['source_id'], row['sha256']) for row in ledger.get('snapshots', [])}
    sources = {}
    for row in ledger['resources']:
        key, name, kind = row['source_id'], row['path'], row['kind']
        check(key not in sources and kind in ('code', 'raw'), 'Unexpected source ' + key)
        parent, prefix = (workspace, 'main') if kind == 'code' else (library, 'docs-raw')
        path = parent / name
        check(name.startswith(prefix + '/') and path.resolve().is_relative_to(parent / prefix)
              and path.is_file(), 'Missing source ' + key)
        actual = operations.digest(path)
        # Several historical code registrations only store their SHA in the citation snapshot.
        valid = actual == row['processed_hash'] if row.get('processed_hash') else (key, actual) in snapshots
        check(valid, 'Source hash mismatch ' + key)
        sources[key] = (kind, name, path)
    return sources


def verify_card(library, sources, card, result):
    import yaml
    path = result['path']
    file = library / path
    check(result['card_id'] == card and path.startswith('knowledge/')
          and file.resolve().is_relative_to(library / 'knowledge'), 'Cross-library result ' + card)
    _, front, body = file.read_text(encoding='utf8').split('---', 2)
    meta = yaml.safe_load(front)
    check(meta['id'] == card and body.strip() == result['body'].strip() and body.strip(), 'Wrong body ' + card)
    expected = set()
    for kind, refs, field in [('raw', 'doc_ref', 'doc_id'), ('code', 'code_ref', 'code_id')]:
        check(result[refs] == meta[refs], 'Changed reference list ' + card)
        for ref in result[refs]:
            key = ref[field]
            source_kind, name, source = sources[key]
            check(source_kind == kind, 'Wrong reference type ' + key)
            expected.add((key, name))
            if kind == 'code':
                lines = source.read_bytes().splitlines()
                start, end = ref['line_start'], ref['line_end']
                check(1 <= start <= end <= len(lines), 'Invalid code range ' + card)
                selection = b'\n'.join(lines[start - 1:end])
                check(selection.strip() and ref.get('symbol', '').encode() in selection, 'Wrong code target ' + card)
    actual = {(s['source_id'], s['path']) for s in result['sources']}
    check(expected and actual == expected, 'Unexpected retrieved sources ' + card)
    return len(result['code_ref'])


def exercise(args, report, env):
    work, cli, node = args.run, args.cli.resolve(strict=True), args.node
    workspace = work / 'test'
    library = workspace / LIBRARY
    report.update(fixture=str(workspace), archive_sha256=operations.digest(args.archive),
                  test_commit=extract(args.archive, workspace))
    report['qos_source'] = recover_qos(library, args.qos_pdf, args.download_qos)
    sources = inventory(workspace)
    report.update(raw=sum(v[0] == 'raw' for v in sources.values()), code=sum(v[0] == 'code' for v in sources.values()))
    check(report['raw'] >= 8 and report['code'] >= 7, 'Incomplete sample inventory')
    package = cli.parents[2]
    meta = json.loads((package / 'package.json').read_bytes())
    check(meta['name'] == '@himate/knowledge-cli' and cli == package / 'distribution/npm/knowledge.js'
          and not (package / 'runtime/deployment/team-usage-policy.json').exists(), 'Expected isolated npm CLI')
    report['cli_version'] = meta['version']

    def run(*command):
        return subprocess.run(command, cwd=work, env=env, text=True, encoding='utf8',
                              check=True, capture_output=True, timeout=90).stdout

    run(node, package / 'distribution/npm/install.js')
    check(run(cli, '--version').strip() == 'knowledge ' + meta['version'], 'Wrong installed CLI version')

    def call(phase, *argv):
        result = operations.checked_result(json.loads(run(cli, *argv, '--knowledge-root', library, '--json')))
        check(result['status'] == 'ok' and result['phase'] == phase, 'Unexpected response to ' + argv[0])
        return result['data']

    indexed = call('reindexed', 'maintain', 'reindex')
    check(not call('passed', 'maintain', 'audit-references')['findings'], 'Reference audit failed')
    report.update(queries=0, cards=0, code_refs=0, verified=[])
    for term, required in EXPECTED.items():
        hits = {hit['card_id'] for hit in call('searched', 'query', 'search', term)['matches']}
        check(hits.issuperset(required), 'Missing test match for ' + term)
        report['queries'] += 1
        for card in required:
            result = call('read', 'query', 'read', card)
            report['code_refs'] += verify_card(library, sources, card, result)
            report['verified'].append(card)
            report['cards'] += 1
    check(indexed['cards'] >= report['cards'] and report['code_refs'] >= 14, 'Incomplete card or code references')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('archive', 'run', 'cli', 'node'):
        parser.add_argument('--' + arg, type=Path, required=True)
    parser.add_argument('--deployment', choices=('linux', 'windows-ssh'), required=True)
    option = parser.add_mutually_exclusive_group()
    option.add_argument('--qos-pdf', type=Path)
    option.add_argument('--download-qos', action='store_true')
    args = parser.parse_args()
    if sys.platform != 'linux' or not args.run.is_absolute() or args.run.resolve() != args.run:
        parser.error('Use a new absolute directory on the Linux execution host')
    fs = subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '-T', str(args.run.parent)], text=True).strip()
    if fs in ('9p', 'drvfs', 'cifs', 'smb3', 'fuse.sshfs'):
        parser.error('Use a local Linux filesystem')
    args.run.mkdir(mode=0o700)
    report = {'deployment': args.deployment, 'startedAt': datetime.now(timezone.utc).isoformat()}
    try:
        args.node = args.node.resolve(strict=True)
        with operations.isolated_environment(args.run, args.node) as env:
            exercise(args, report, env)
        report['status'] = 'PASS'
    except Exception as error:
        report.update(status='FAIL', error=str(error)[:400])
    output = args.run / 'samples.json'
    operations.write(output, json.dumps(report, indent=2) + '\n')
    print(report['status'], output, report.get('error', ''))
    return int(report['status'] != 'PASS')


if __name__ == '__main__':
    sys.exit(main())
