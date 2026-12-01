import json
import tempfile
import unittest
from pathlib import Path

from .inventory import save
from .period_shard import prepare_scope


class PeriodScopeTests(unittest.TestCase):
    def fixture(self,root):
        parent=root/'parent';fact=root/'fact';parent.mkdir();fact.mkdir()
        rows=[dict(event_id=str(i),revision='revision',body_sha256=str(i)*64) for i in [1,2]]
        base=dict(case_id='parent',user_id=58,timeline='timeline.sqlite',period=dict(start='2026-11-09',end='2026-11-16'),records=rows)
        save(parent/'manifest.json',base)
        save(fact/'manifest.json',{k:v for k,v in dict(base,records=rows[:1]).items() if k!='period'})
        return parent,fact

    def test_subset_preserves_parent_period_and_never_closes_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);parent,fact=self.fixture(root);target=root/'period'
            value=prepare_scope(parent,fact,target)
            self.assertEqual(value['period'],json.loads((parent/'manifest.json').read_text())['period'])
            self.assertNotEqual(value['case_id'],'parent')
            self.assertFalse(json.loads((target/'period-shard.json').read_text())['source_complete'])

    def test_outside_or_duplicate_source_cannot_create_scope(self):
        for mode in ['outside','duplicate','other_period']:
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);parent,fact=self.fixture(root)
                value=json.loads((fact/'manifest.json').read_text())
                if mode=='outside':value['records'][0]['revision']='another'
                elif mode=='duplicate':value['records']*=2
                else:value['period']=dict(start='2026-11-16',end='2026-11-23')
                save(fact/'manifest.json',value)
                with self.assertRaisesRegex(ValueError,'冻结来源'):
                    prepare_scope(parent,fact,root/'period')
                self.assertFalse((root/'period').exists())
