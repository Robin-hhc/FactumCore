"""Verify archived benchmark data and rebuild client-to-client comparisons, offline."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def measurements(path):
    return [r for line in path.read_text(encoding='utf-8-sig').splitlines()
            if line.strip() and (r := json.loads(line)).get('kind') == 'measurement']


def main():
    manifest = load(ROOT / 'manifest.json')
    for entry in manifest['files']:
        target = ROOT / entry['file']
        assert target.resolve().is_relative_to(ROOT.resolve())
        assert sha256(target.read_bytes()).hexdigest() == entry['sha256'], entry['file']
    local, ssh = measurements(ROOT/'local/http.jsonl'), measurements(ROOT/'ssh/http.jsonl')
    assert len(local) == len(ssh) == 65
    assert all(row['ok'] for row in local + ssh)
    for side in ['local', 'ssh']:
        rows = [json.loads(x) for x in (ROOT/side/'http.jsonl').read_text().splitlines() if x]
        assert rows[-1]['kind'] == 'complete' and rows[-1]['ok']
        assert rows[-1]['groups'] == 3 and rows[-1]['failures'] == 0
    count = 0
    with (ROOT/'comparison.csv').open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            name = row['operation']
            a = [v['durationMs'] for v in local if v['name'] == name and v['group'] in (1,2,3)]
            b = [v['durationMs'] for v in ssh if v['name'] == name and v['group'] in (1,2,3)]
            assert len(a) == len(b) == 3, name
            assert abs(median(a) - float(row['local_client_median_ms'])) < 0.0011, name
            assert abs(median(b) - float(row['ssh_client_median_ms'])) < 0.0011, name
            assert abs(round(median(b)/median(a), 4) - float(row['client_ratio_ssh_over_local'])) < 0.00001, name
            count += 1
    assert count == 20
    for phase in ['api-trace','ui-trace']:
        summary = load(ROOT/'ssh'/phase/'summary.json')
        assert summary['localCliStarts'] == 0 and summary['localCliZero']
    print(json.dumps({'ok':True,'archiveFilesVerified':len(manifest['files']),
                      'localMeasurements':len(local),'sshMeasurements':len(ssh),
                      'sameBoundaryComparisons':count,'localCliZeroBothSshPhases':True}))


if __name__ == '__main__':
    main()
