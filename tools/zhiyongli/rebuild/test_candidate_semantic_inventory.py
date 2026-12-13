"""研究输入隔离、原件绑定和完整处理的程序检查，不是模型语义金标。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from . import candidate_semantic_inventory as study
from .inventory import save
from .timeline import digest


class SemanticInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.goal=dict(event_id='q',start=0,end=4,text='合成问题',body_sha256='a'*64)
        self.source=self.record('s','合成来源：方案A支持同时执行。')
        self.artifact=self.record('a','## 标题\n方案A支持并行执行。\n欢迎继续提问。')

    def record(self,key,body):
        return dict(event_id=key,body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                    spans=[dict(span_id='S0',start=0,end=len(body),text=body)])

    def input(self,mode,**extra):
        result=dict(version=study.VERSION,mode=mode,goals=[self.goal],research_only=True,
                    score_changes_allowed=False,production_import_allowed=False,**extra)
        result['sha256']=digest(result);return result

    def atom(self,key='c1'):
        return dict(id=key,subject='方案A',property='执行方式',value='并行执行',scope='合成文本')

    def source_result(self):
        atom=self.atom('s1');atom['value']='同时执行';atom['refs']=[dict(event_id='s',span_id='S0')];atom['source_quote']='方案A支持同时执行。'
        return dict(entries=[atom],limitations=['合成资料，仅检查接口，不证明同时与并行的语义关系。'])

    def artifact_result(self):
        return dict(units=[dict(id='u1',event_id='a',quote=self.artifact['spans'][0]['text'],kind='assertion',
                               reason='保留原段及其全部命题供后续遗漏核查',claims=[self.atom()])],limitations=[])

    def stored(self,value,result):
        proof=dict(version=study.VERSION,mode=value['mode'],input_sha256=value['sha256'],result=result,
                   research_only=True,score_changes_allowed=False,production_import_allowed=False)
        proof['sha256']=digest(proof);return proof

    def comparison(self):
        source=self.input('source',sources=[self.source]);artifact=self.input('artifact',artifacts=[self.artifact])
        return self.input('compare',sources=[self.source],artifacts=[self.artifact],
            source_inventory=self.stored(source,self.source_result()),artifact_inventory=self.stored(artifact,self.artifact_result()))

    def write_input(self,value):save(self.root/'semantic-input.json',value)

    def test_stage_inputs_cannot_leak_other_material_or_old_labels(self):
        for mode,extra in [('source',dict(sources=[self.source],artifacts=[self.artifact])),
                           ('artifact',dict(artifacts=[self.artifact],old_score=80))]:
            self.write_input(self.input(mode,**extra))
            with self.assertRaisesRegex(ValueError,'泄漏'):study.packet(self.root)
        value=self.input('source',sources=[self.source]);self.write_input(value)
        self.assertEqual(study.packet(self.root),value)
        value['sources'][0]['spans'][0]['text']='原件被改写';self.write_input(value)
        with self.assertRaisesRegex(ValueError,'身份'):study.packet(self.root)

    def test_source_quote_references_must_resolve_to_actual_stage(self):
        value=self.input('source',sources=[self.source]);result=self.source_result()
        study.validate(value,result)
        result['entries'][0]['refs']=[dict(event_id='a',span_id='S0')]
        with self.assertRaisesRegex(ValueError,'未在本阶段'):study.validate(value,result)

    def test_artifact_classification_retains_context_without_forcing_punctuation_to_be_facts(self):
        value=self.input('artifact',artifacts=[self.artifact]);result=self.artifact_result()
        study.validate(value,result)
        result['units'][0]['quote']='方案A支持并行执行。'
        with self.assertRaisesRegex(ValueError,'未分类正文'):study.validate(value,result)
        result['units']=[dict(id='heading',event_id='a',quote='## 标题',kind='context',reason='可见标题，仍供独立遗漏检查',claims=[]),
                         dict(id='body',event_id='a',quote='方案A支持并行执行。',kind='assertion',reason='实际命题',claims=[self.atom()]),
                         dict(id='offer',event_id='a',quote='欢迎继续提问。',kind='context',reason='后续邀请，仍保留原文',claims=[])]
        study.validate(value,result)
        result['units'][0]['claims']=[self.atom('c2')]
        with self.assertRaisesRegex(ValueError,'纯上下文'):study.validate(value,result)

    def test_comparison_binds_both_frozen_independent_inventories_to_current_sources(self):
        value=self.comparison();self.write_input(value);self.assertEqual(study.packet(self.root),value)
        value['sources']=[self.record('s','另一个来源范围')];value['sha256']=digest({k:v for k,v in value.items() if k!='sha256'})
        self.write_input(value)
        with self.assertRaisesRegex(ValueError,'范围不一致'):study.packet(self.root)

    def test_missing_premises_or_new_source_cannot_be_hidden_by_a_supported_label(self):
        value=self.comparison()
        result=dict(findings=[dict(claim_id='c1',relation='uncertain',source_ids=['s1'],additional_source_refs=[],
                                  scope_status='matched',reason='合成未知，不假定语义支持',missing_premises=['执行方式是否等价'])],
                    coverage_issues=['标题或上下文是否还有遗漏主张须独立核查'],limitations=[])
        study.validate(value,result)
        for field,change in [('missing_premises',['前提未证']),('scope_status','unclear'),
                             ('additional_source_refs',[dict(event_id='s',span_id='S0')])]:
            attempt=deepcopy(result);finding=attempt['findings'][0];finding.update(relation='supported',missing_premises=[]);finding[field]=change
            with self.assertRaisesRegex(ValueError,'不授支持'):study.validate(value,attempt)
        result['findings']=[]
        with self.assertRaisesRegex(ValueError,'保留全部'):study.validate(value,result)

    def test_only_actual_sent_full_prompt_can_freeze_result_and_freezing_is_immutable(self):
        value=self.input('source',sources=[self.source]);self.write_input(value);result=self.source_result()
        with self.assertRaisesRegex(ValueError,'当前实际请求未交付'):study.finish(self.root,result)
        save(self.root/'run-state.json',dict(requests=1));save(self.root/'request-1.json',dict(payload=dict(messages=[dict(role='user',content=study.prompt(value))])))
        accepted=study.finish(self.root,result);self.assertFalse(accepted['semantic_correctness_verified'])
        original=(self.root/'submitted.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'已冻结'):study.finish(self.root,result)
        self.assertEqual((self.root/'submitted.json').read_bytes(),original)

    def test_sdk_single_text_block_keeps_exact_prompt_and_rejects_truncation_or_extra_blocks(self):
        value=self.input('source',sources=[self.source]);expected=study.prompt(value)
        for index,content in enumerate([[dict(type='text',text=expected)],
                [dict(type='text',text=expected[:-1])],
                [dict(type='text',text=expected),dict(type='text',text='不属于独立输入的旧判断')]]):
            directory=self.root/str(index);directory.mkdir()
            save(directory/'semantic-input.json',value);save(directory/'run-state.json',dict(requests=1))
            save(directory/'request-1.json',dict(payload=dict(messages=[dict(role='user',content=content)])))
            if index==0:self.assertTrue(study.finish(directory,self.source_result())['saved'])
            else:
                with self.assertRaisesRegex(ValueError,'当前实际请求未交付'):study.finish(directory,self.source_result())
                self.assertFalse((directory/'submitted.json').exists())

    def test_literal_source_sentence_must_be_inside_contiguous_cited_windows(self):
        row=self.source_result()['entries'][0];row.update(source_quote='乙丙')
        def original(body,spans):
            result=self.record('s',body);result['spans']=[dict(span_id='S'+str(a),start=a,end=b,text=body[a:b]) for a,b in spans];return result
        adjacent=original('甲乙丙丁',[(0,2),(2,4)]);available=study.records([adjacent])
        row['refs']=[dict(event_id='s',span_id='S0'),dict(event_id='s',span_id='S2')]
        study.source_quote(row,available)
        row['refs']=row['refs'][:1]
        with self.assertRaisesRegex(ValueError,'source_quote不在所填refs'):study.source_quote(row,available)
        gap=original('甲乙隔丙丁',[(0,2),(2,3),(3,5)])
        row['refs']=[dict(event_id='s',span_id='S0'),dict(event_id='s',span_id='S3')]
        with self.assertRaisesRegex(ValueError,'source_quote不在所填refs'):study.source_quote(row,study.records([gap]))

    def test_unit_batches_are_atomic_immutable_and_do_not_close_incomplete_artifact(self):
        value=self.input('artifact',artifacts=[self.artifact]);self.write_input(value)
        save(self.root/'run-state.json',dict(requests=1));save(self.root/'request-1.json',dict(payload=dict(messages=[dict(role='user',content=study.prompt(value))])))
        unit=self.artifact_result()['units'][0];wrong=deepcopy(unit);wrong.update(id='goal',event_id='q')
        with self.assertRaisesRegex(ValueError,r'units\[1\].*允许记录'):
            study.finish(self.root,dict(units=[unit,wrong]),'save_units')
        self.assertFalse((self.root/'semantic-units.json').exists())
        first=deepcopy(unit);first['quote']='方案A支持并行执行。'
        study.finish(self.root,dict(units=[first]),'save_units')
        before=(self.root/'semantic-units.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'未分类正文'):study.finish(self.root,dict(limitations=[]))
        with self.assertRaisesRegex(ValueError,'不可改写'):study.finish(self.root,dict(units=[unit]),'save_units')
        self.assertEqual((self.root/'semantic-units.json').read_bytes(),before)
        remaining=[dict(id='heading',event_id='a',quote='## 标题',kind='context',reason='标题',claims=[]),
                   dict(id='offer',event_id='a',quote='欢迎继续提问。',kind='context',reason='邀请',claims=[])]
        study.finish(self.root,dict(units=remaining),'save_units');study.finish(self.root,dict(limitations=[]))
        stored=json.loads((self.root/'submitted.json').read_text());self.assertEqual(len(stored['result']['units']),3)
        self.assertEqual(stored['result']['units'][0],first)


if __name__=='__main__':unittest.main()
