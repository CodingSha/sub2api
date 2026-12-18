import gzip
import copy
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
from . import v116_artifacts
from .v116_artifacts import image_ids, production_config, validate_production_config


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


class ProductionConfigTests(unittest.TestCase):
    def baseline(self):
        return dict(schema_version=1, observed_at='2026-12-18T23:28:22+08:00',
                    project_directory=v116_artifacts.PRODUCTION_DIRECTORY,
                    compose_files=[dict(path=p, sha256='a'*64) for p in v116_artifacts.PRODUCTION_COMPOSE],
                    environment_files=[dict(path=p, sha256='b'*64) for p in v116_artifacts.PRODUCTION_ENV],
                    application=dict(container_id='c'*64, image=v116_artifacts.APP_IMAGE,
                                     environment_sha256='d'*64, started_at='2026-12-18T07:45:58Z'),
                    worker=dict(container_id='e'*64, image=v116_artifacts.OLD_WORKER,
                                environment_sha256='f'*64, started_at='2026-12-17T04:45:12Z'),
                    production_touched=False)

    def test_complete_live_configuration_only(self):
        value = self.baseline()
        self.assertEqual(validate_production_config(value), value)
        bad = []
        for field, replacement in [('project_directory', '/old'), ('production_touched', True),
                                   ('observed_at', '2026-12-18T23:28:22')]:
            case = copy.deepcopy(value)
            case[field] = replacement
            bad.append(case)
        for field in ('compose_files', 'environment_files'):
            case = copy.deepcopy(value)
            case[field] = case[field][:-1]
            bad.append(case)
        for field in ('application', 'worker'):
            for key, replacement in [('environment_sha256', 'missing'), ('image', 'sha256:'+'0'*64)]:
                case = copy.deepcopy(value)
                case[field][key] = replacement
                bad.append(case)
        case = copy.deepcopy(value)
        case['app_env'] = 'runtime-app-0.2.28.env'
        bad.append(case)
        for case in bad:
            with self.subTest(case=case), self.assertRaises(ValueError):
                validate_production_config(case)

    def test_config_receipt_and_embedded_binding_cannot_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'production.json'
            value = self.baseline()
            raw = json.dumps(value).encode()
            path.write_bytes(raw)
            d = dict(production_baseline=value, production_baseline_sha256=digest(value),
                     artifacts=dict(production_baseline=dict(path=str(path), sha256=hashlib.sha256(raw).hexdigest())))
            self.assertEqual(production_config(d), value)
            changed = copy.deepcopy(d)
            changed['production_baseline']['worker']['environment_sha256'] = '0'*64
            with self.assertRaises(ValueError):
                production_config(changed)
            path.write_bytes(raw+b' ')
            with self.assertRaises(ValueError):
                production_config(d)

    def test_rollback_preserves_current_application_and_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            app = out/'baseline'
            app.mkdir()
            (app/'sub2api').write_bytes(b'baseline-0.2.30')
            old_image = out/'old-worker.tar'
            old_image.write_bytes(b'original-worker')
            check = out/'src'/v116_artifacts.ROLLBACK_CHECK
            check.parent.mkdir(parents=True)
            check.write_text('# 同版回退边界检查')
            runtime = out/'runtime.json'
            baseline = self.baseline()
            runtime.write_text(json.dumps(dict(production_baseline=baseline)))
            d = dict(source_commit='a'*40, production_baseline_sha256=digest(baseline),
                     artifacts=dict(runtime_config=dict(path=str(runtime))))
            with patch.object(v116_artifacts, 'BASE_APP', app), patch.object(v116_artifacts, 'APP_SHA', hashlib.sha256(b'baseline-0.2.30').hexdigest()), patch.object(v116_artifacts, 'image_ids', return_value={v116_artifacts.OLD_WORKER}), patch.object(v116_artifacts, 'git', return_value='1797600000'):
                v116_artifacts.rollback(out, d, old_image)
            with tarfile.open(out/'rollback.tar') as archive:
                meta = json.load(archive.extractfile('rollback.json'))
                self.assertEqual(archive.extractfile('sub2api').read(), b'baseline-0.2.30')
                self.assertEqual(meta['production_baseline'], baseline)
                self.assertEqual(meta['production_baseline_sha256'], digest(baseline))
                self.assertNotIn('app_env', meta)
                self.assertTrue(meta['preserve_database'])
                self.assertTrue(meta['preserve_checkpoints'])
