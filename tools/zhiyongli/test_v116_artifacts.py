import gzip
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import v116_snapshot
from .release_gate_v116 import digest, verify_release_build
from .v116_artifacts import image_ids


class ReleaseBuildTests(unittest.TestCase):
    def test_release_requires_clean_pushed_commit(self):
        commit = 'a'*40
        head = ['feature-zhiyongli', commit, '', commit+'\trefs/heads/feature-zhiyongli']
        with patch.object(v116_snapshot, 'run', side_effect=head):
            v116_snapshot.require_release_head(commit)
        for index, value in enumerate(['codex/other', 'b'*40, ' M changed.py', 'b'*40+'\trefs/heads/feature-zhiyongli']):
            with patch.object(v116_snapshot, 'run', side_effect=head[:index]+[value]), self.assertRaises(ValueError):
                v116_snapshot.require_release_head(commit)

    def test_release_must_match_separate_archive_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            app, other, receipt = (Path(tmp)/name for name in ('app','other','build.json'))
            app.write_bytes(b'app')
            other.write_bytes(b'app')
            sha = hashlib.sha256(b'app').hexdigest()
            record = dict(commit='a'*40, branch='feature-zhiyongli', version='0.2.28', built_at='date',
                          binary_sha256=sha, build_type='source', frontend_files={'index.html':'sha'})
            receipt.write_text(json.dumps(record))
            d = dict(source_commit=record['commit'], release_commit=record['commit'], frozen_test_differences=[],
                     baseline_version=record['version'], build_date=record['built_at'], frontend_files_sha256=digest(record['frontend_files']),
                     artifacts=dict(application_binary=dict(path=str(app),sha256=sha),release_build=dict(path=str(receipt)),
                                    archive_rebuild=dict(path=str(other),sha256=sha)))
            verify_release_build(d)
            for field in (dict(release_commit=None), dict(frozen_test_differences=['test.py']), dict(frontend_files_sha256='wrong')):
                with self.assertRaises(ValueError):
                    verify_release_build(dict(d, **field))
            for field in (dict(path=str(app)), dict(sha256='wrong')):
                with patch.dict(d['artifacts']['archive_rebuild'],field), self.assertRaises(ValueError):
                    verify_release_build(d)


class RollbackArchiveTests(unittest.TestCase):
    def test_legacy_archive_must_match_uncompressed_layers(self):
        layers = [b'first', b'second']
        hashes = ['sha256:'+hashlib.sha256(layer).hexdigest() for layer in layers]
        config = json.dumps({'rootfs': {'diff_ids': hashes}}).encode()

        def archive(parts):
            data = io.BytesIO()
            files = {f'{i}/layer.tar': part for i, part in enumerate(parts)}
            files['manifest.json'] = json.dumps([{'Config': 'config.json', 'Layers': list(files)}]).encode()
            files['config.json'] = config
            with tarfile.open(fileobj=data, mode='w') as tar:
                for name, body in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(body)
                    tar.addfile(info, io.BytesIO(body))
            data.seek(0)
            return data

        compressed = gzip.compress(layers[1])
        expected = {'sha256:'+hashlib.sha256(config).hexdigest()}
        self.assertEqual(image_ids(archive(layers)), expected)
        self.assertEqual(image_ids(archive([layers[0], compressed])), expected)
        for parts in (layers[:1], layers[::-1], [b'broken', b'broken'], [layers[0], compressed[:-5]]):
            with self.assertRaises(ValueError):
                image_ids(archive(parts))
