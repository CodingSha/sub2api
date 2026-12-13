"""生产只读来源副本的身份、完整性和路径边界。"""
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import unittest

from . import shadow_sources
from .evidence import freeze_period
from . import test_evidence as fixtures


class ShadowSourceTests(unittest.TestCase):
    setUp=fixtures.EvidenceTests.setUp
    tearDown=fixtures.EvidenceTests.tearDown

    def capsule(self, *, extra=None, bad_file=False):
        period=self.root/'period'
        freeze_period(self.root/'timeline.sqlite',self.root/'source.sqlite',period,'fixture',
                      '2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00',[179,230])
        folder=self.root/'input';(folder/'indexed').mkdir(parents=True)
        shutil.copyfile(period/'manifest.json',folder/'manifest.json')
        for name in ('timeline.sqlite','base-timeline.sqlite'):
            shutil.copyfile(self.root/'timeline.sqlite',folder/'indexed'/name)
        for name in ('report.json','quality-rule.json','job.json'):
            (folder/name).write_text('{}')
        receipt=dict(job='123',files={name:dict(bytes=(folder/name).stat().st_size,
                     sha256=shadow_sources.fingerprint(folder/name)) for name in shadow_sources.FILES})
        if bad_file:receipt['files']['manifest.json']['sha256']='0'*64
        archive=self.root/'source.tar'
        with tarfile.open(archive,'w') as handle:
            for name in shadow_sources.FILES:handle.add(folder/name,arcname='123/'+name)
            data=json.dumps(receipt).encode();info=tarfile.TarInfo('export-receipt.json');info.size=len(data)
            handle.addfile(info,io.BytesIO(data))
            if extra is not None:
                member=tarfile.TarInfo(extra);member.size=0;handle.addfile(member,io.BytesIO())
        return archive,shadow_sources.fingerprint(archive),json.loads((period/'manifest.json').read_text())

    def test_relocation_preserves_source_records_and_creates_new_identity(self):
        archive,sha,original=self.capsule();target=self.root/'shadow'
        result=shadow_sources.import_archive(archive,target,sha)
        copied=json.loads((target/'period/manifest.json').read_text())
        self.assertEqual(copied['records'],original['records'])
        self.assertEqual(copied['period'],original['period'])
        self.assertNotEqual(copied['case_id'],original['case_id'])
        self.assertEqual(copied['source_relocation']['original_case_id'],original['case_id'])
        self.assertFalse(result['production_source_modified'])
        self.assertEqual(json.loads((target/'original/123/manifest.json').read_text()),original)

    def test_unfinished_or_altered_archive_is_rejected(self):
        archive,_,_=self.capsule()
        with self.assertRaisesRegex(ValueError,'摘要不符'):
            shadow_sources.import_archive(archive,self.root/'shadow','0'*64)

    def test_file_hash_is_checked_after_archive_hash(self):
        archive,sha,_=self.capsule(bad_file=True)
        with self.assertRaisesRegex(ValueError,'逐文件摘要'):
            shadow_sources.import_archive(archive,self.root/'shadow',sha)

    def test_path_traversal_and_unregistered_files_are_rejected(self):
        archive,sha,_=self.capsule(extra='../outside')
        with self.assertRaisesRegex(ValueError,'未登记文件'):
            shadow_sources.import_archive(archive,self.root/'shadow',sha)
        self.assertFalse((self.root/'outside').exists())


if __name__=='__main__':
    unittest.main()
