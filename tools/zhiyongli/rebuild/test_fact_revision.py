"""说明修订不改变事实，未受影响复查复用，父版本变动和未知请求均阻断。"""
import copy
import json
from pathlib import Path
import unittest

from .fact_revision import prepare,dispatch,prepare_review,verify
from .review import dispatch as review_dispatch
from . import test_period as period_fixtures


class FactRevisionTests(unittest.TestCase):
    def setUp(self):
        period_fixtures.PeriodTests.setUp(self)
        period_fixtures.PeriodTests.field_review_scope(self,'limitations')
        self.parent=self.root/'field-facts';self.review=self.root/'field-review'
        self.revision=self.root/'field-revision'
        self.original=json.loads((self.parent/'submitted.json').read_text())
        prepare(self.parent,self.review,self.revision,'t1')

    def ref(self,*args,**kwargs):return period_fixtures.PeriodTests.ref(self,*args,**kwargs)
    def tearDown(self):period_fixtures.PeriodTests.tearDown(self)

    def repaired(self):
        dispatch(self.revision,'read',{})
        result=dispatch(self.revision,'submit',dict(limitations=['工具执行与结果验收尚未独立核对。'],reason='移除混入限制说明的序列化片段'))
        for name in ('run-state.json','request-1.json','response-1.json'):
            (self.revision/name).write_bytes((self.parent/name).read_bytes())
        return result

    def test_model_can_change_only_limits_and_old_candidate_stays_intact(self):
        result=self.repaired()
        expected=copy.deepcopy(self.original);expected['tasks'][0]['limitations']=['工具执行与结果验收尚未独立核对。']
        self.assertEqual(json.loads((self.revision/'submitted.json').read_text()),expected)
        self.assertEqual(json.loads((self.parent/'submitted.json').read_text()),self.original)
        self.assertEqual(result['invalidation']['fact_ids'],[])
        self.assertEqual(result['invalidation']['period_judgments'],[])
        self.assertIn('qualification',result['invalidation']['regenerate'])
        with self.assertRaisesRegex(ValueError,'分配一次修订'):
            prepare(self.parent,self.review,self.root/'again','t1')

    def test_extra_fields_unexposed_material_and_unchanged_field_are_rejected(self):
        material=dispatch(self.revision,'read',{})
        self.assertTrue(material['source_delivery'])
        for row in material['source_delivery']:
            self.assertLessEqual(row['exposed_chars'],row['available_chars'])
            self.assertTrue(all(0<=start<=end<=row['available_chars'] for start,end in row['ranges']))
        with self.assertRaisesRegex(ValueError,'结构字段'):
            dispatch(self.revision,'submit',dict(limitations=[],reason='越界',goal='新目标'))
        with self.assertRaisesRegex(ValueError,'没有发生修订'):
            dispatch(self.revision,'submit',dict(limitations=self.original['tasks'][0]['limitations'],reason='原样返回'))
        (self.revision/'execution-policy.json').write_text('{"require_model_exposure":true}')
        with self.assertRaisesRegex(ValueError,'尚未实际进入模型输入'):
            dispatch(self.revision,'submit',dict(limitations=['新说明'],reason='必须先交付'))

    def test_parent_changes_and_unknown_model_request_prevent_reuse(self):
        with (self.parent/'submitted.json').open('a') as stream:stream.write(' ')
        with self.assertRaisesRegex(ValueError,'原候选、复查或引用回执已改变'):verify(self.revision)
        (self.parent/'submitted.json').write_text(json.dumps(self.original))
        (self.parent/'response-1.json').unlink()
        with self.assertRaisesRegex(ValueError,'请求结果已核清'):
            prepare(self.parent,self.review,self.root/'unknown','t1')

    def test_incremental_review_rechecks_one_field_and_keeps_all_other_findings(self):
        self.repaired();target=self.root/'incremental-review'
        result=prepare_review(self.revision,target)
        previous=json.loads((self.review/'submitted.json').read_text())
        self.assertEqual(result,dict(retained_targets=len(previous['findings'])-1,new_targets=1))
        head=review_dispatch(target,'read',{})
        page=review_dispatch(target,'page',dict(page=head['next_page']))
        self.assertEqual(page['review_targets'],[dict(target_type='task',target_id='t1#limitations')])
        row=dict(target_type='task',target_id='t1#limitations',status='supported',reason='限制说明可读且保留结果未知',
                 issues=[],source_ids=['c1'],stage_check=None,band_check=None)
        review_dispatch(target,'stage',dict(findings=[row]))
        review_dispatch(target,'submit',dict(limitations=['仅新增复核修订字段，其他意见继承原审查。']))
        checked=json.loads((target/'submitted.json').read_text())
        retained=[f for f in previous['findings'] if f['target_id']!='t1#limitations']
        self.assertTrue(all(f in checked['findings'] for f in retained))
        self.assertEqual(checked['incremental_review']['inherited_targets'],len(retained))
        with self.assertRaisesRegex(ValueError,'分配一次复查'):
            prepare_review(self.revision,self.root/'another-review')

    def test_fact_change_cannot_be_hidden_as_notes_and_inherited_opinion_cannot_change(self):
        self.repaired()
        path=self.revision/'submitted.json';value=json.loads(path.read_text())
        value['tasks'][0]['process'][0]['text']='伪造新事实';path.write_text(json.dumps(value))
        validation=json.loads((self.revision/'validation.json').read_text())
        from .timeline import digest
        validation['candidate_sha256']=digest(value);(self.revision/'validation.json').write_text(json.dumps(validation))
        with self.assertRaisesRegex(ValueError,'越过限制说明边界'):prepare_review(self.revision,self.root/'unsafe')
        value['tasks'][0]['process'][0]['text']=self.original['tasks'][0]['process'][0]['text']
        path.write_text(json.dumps(value));validation['candidate_sha256']=digest(value)
        (self.revision/'validation.json').write_text(json.dumps(validation))
        target=self.root/'safe';prepare_review(self.revision,target)
        staged=json.loads((target/'review-staged.json').read_text());staged[0]['reason']='擅自改写'
        (target/'review-staged.json').write_text(json.dumps(staged))
        with self.assertRaisesRegex(ValueError,'原样继承'):review_dispatch(target,'read',{})


if __name__=='__main__':unittest.main()
