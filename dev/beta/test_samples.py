"""Exercise the sample checks without network, a working copy or an installed CLI."""
from io import BytesIO
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

if __package__:
    from . import samples
else:
    import samples


class SamplesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.library = self.work / samples.LIBRARY
        self.pdf = self.library / samples.QOS
        self.pdf.parent.mkdir(parents=True)

    def test_archive_requires_frozen_commit_and_scoped_paths(self):
        archive = self.work / 'test.zip'
        for n, (commit, path) in enumerate([(b'', 'main/item.c'), (b'a'*40, 'main/../../outside.c'),
                                             (b'a'*40, 'himate/himate-tools/knowledge-cli/package.json')]):
            with zipfile.ZipFile(archive, 'w') as stream:
                stream.comment = commit
                stream.writestr(path, b'bad')
            with self.assertRaises(ValueError):
                samples.extract(archive, self.work / str(n))
        self.assertFalse((self.work / 'outside.c').exists())
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.comment = b'b'*40
            stream.writestr('main/source.c', b'ok')
        self.assertEqual(samples.extract(archive, self.work / 'input'), 'b'*40)

    def test_missing_or_modified_qos_does_not_silently_substitute_bytes(self):
        offline = self.work / 'source.pdf'
        offline.write_bytes(b'bad')
        with patch.object(samples, 'urlopen') as network:
            with self.assertRaisesRegex(ValueError, 'Missing IEEE'):
                samples.recover_qos(self.library, None, False)
            with self.assertRaisesRegex(ValueError, 'digest'):
                samples.recover_qos(self.library, offline, False)
            self.assertFalse(self.pdf.exists())
            self.pdf.write_bytes(b'wrong archive')
            with self.assertRaisesRegex(ValueError, 'digest'):
                samples.recover_qos(self.library, None, True)
            network.assert_not_called()

    def test_pinned_download_is_checked_and_reused_offline(self):
        with patch.multiple(samples, QOS_BYTES=2, QOS_SHA256=hashlib.sha256(b'ok').hexdigest()), \
                patch.object(samples, 'urlopen', return_value=BytesIO(b'ok')) as network:
            self.assertEqual(samples.recover_qos(self.library, None, True), 'download')
            self.assertEqual(samples.recover_qos(self.library, None, True), 'archive')
            network.assert_called_once_with(samples.QOS_URL, timeout=45)

    def test_active_sources_and_historical_hashes(self):
        code = self.work / 'main/item.c'
        code.parent.mkdir()
        code.write_bytes(b'code')
        self.pdf.write_bytes(b'pdf')
        (self.library / 'config.yml').write_text('{"code_root":"../../main"}')
        (self.library / 'governance').mkdir()
        ledger = {'resources': [{'kind': 'code', 'path': 'main/item.c', 'source_id': 'code'},
                                {'kind': 'raw', 'path': samples.QOS, 'source_id': 'doc',
                                 'processed_hash': samples.operations.digest(self.pdf)}],
                  'snapshots': [{'source_id': 'code', 'sha256': samples.operations.digest(code)}]}
        (self.library / 'governance/sources.lock.yaml').write_text(json.dumps(ledger))
        self.assertEqual(set(samples.inventory(self.work)), {'doc', 'code'})
        code.write_bytes(b'different')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            samples.inventory(self.work)

    def test_read_checks_source_and_symbol_not_just_id(self):
        card = self.library / 'knowledge/sample.md'
        card.parent.mkdir()
        meta = {'id': 'sample', 'doc_ref': [], 'code_ref': [
            {'code_id': 'src', 'line_start': 1, 'line_end': 1, 'symbol': 'wanted'}]}
        card.write_text('---\n' + json.dumps(meta) + '\n---\nSample\n')
        result = {**meta, 'card_id': 'sample', 'path': 'knowledge/sample.md', 'body': 'Sample',
                  'sources': [{'source_id': 'src', 'path': 'main/item.c'}]}
        source = self.work / 'item.c'
        sources = {'src': ('code', 'main/item.c', source)}
        source.write_bytes(b'int wanted(void);')
        self.assertEqual(samples.verify_card(self.library, sources, 'sample', result), 1)
        source.write_bytes(b'int unexpected(void);')
        with self.assertRaisesRegex(ValueError, 'code target'):
            samples.verify_card(self.library, sources, 'sample', result)


if __name__ == '__main__':
    unittest.main()
