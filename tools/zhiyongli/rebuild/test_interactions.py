"""人机问答回答与AI问题、普通工具日志、未配对返回必须分开。"""
import base64
import json
from pathlib import Path
import tempfile
import unittest

from .analysis import source_fact,validate,VERSION
from .evidence import Evidence,freeze_records,INTERACTION_POLICY,source_contract_compatibility
from .stream_source import build_index
from .timeline import build
from .period import validate_fact_support


class InteractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)

    def tearDown(self):self.temporary.cleanup()

    def scope(self,*,tool='AskUserQuestion',reply_question='选择交付形式？',paired=True,duplicate=False,policy=INTERACTION_POLICY):
        original=self.root/'original';original.mkdir()
        invocation='Tool: '+tool+'\nCall ID: ask-1\nType: function\n\n'+json.dumps(
            {'questions':[{'question':'选择交付形式？','options':[{'label':'表格'},{'label':'文章'}]}]},ensure_ascii=False)
        reply='Call ID: ask-1\nType: tool_result\n\n· '+reply_question+' → 表格'
        events=[{'kind':'tool_call','text':invocation}]
        if duplicate:events.append(dict(events[0]))
        events.append({'kind':'tool_result','text':reply})
        fields=['1','fixture','session','1','scope','fixture','fixture@example.invalid',
            '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
            base64.b64encode(json.dumps({'audit_events':events},ensure_ascii=False).encode()).decode(),
            base64.b64encode(b'').decode(),'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
        (original/'fixture.tsv').write_text('\t'.join(fields)+'\n')
        source=self.root/'source.sqlite';timeline=self.root/'timeline.sqlite';output=self.root/'result.json'
        build_index(original,source,output);build(source,timeline,output)
        import sqlite3
        with sqlite3.connect(timeline) as db:
            ids=[row[0] for row in db.execute('SELECT id FROM events ORDER BY position')]
        freeze_records(timeline,self.root/'scope','fixture',ids if paired else ids[-1:],interaction_policy=policy)
        return Evidence(self.root/'scope')

    def test_paired_channel_is_candidate_and_only_answer_can_support_person_fact(self):
        e=self.scope()
        try:
            page=e.dispatch('input_contexts',{},'inputs.json')
            self.assertEqual(page['input_event_ids'],['r2'])
            answer=next(row for row in page['records'] if row['event_id']=='r2')
            self.assertEqual(answer['protocol_role'],'tool')
            self.assertEqual(next(row['text'] for row in answer['spans'] if row['span_id']=='A1'),'表格')
            value=dict(input_attributions=[dict(event_id='r2',kind='person_instruction',reason='问答选择',refs=[dict(event_id='r2',span_id='A1')])])
            fact=source_fact(value,dict(id='p1',text='选择表格交付',refs=[dict(event_id='r2',span_id='A1')],person_stage='explicit_choice'),e)
            self.assertEqual((fact['subject'],fact['evidence_stage']),('person_instruction','explicit_choice'))
            validate_fact_support(dict(support=fact['refs']),[fact],e)
            value.update(version=VERSION,case_id=e.manifest['case_id'],judgments=[],limitations=[],
                tasks=[dict(id='t1',title='选择交付形式',goal='表格交付',goal_state='observed',
                    goal_refs=[dict(event_id='r2',span_id='A1')],process=[fact],outcome='未见产物',outcome_refs=[],limitations=[])])
            validate(value,e)
            fact['refs']=[dict(event_id='r2',span_id='L4')]
            with self.assertRaisesRegex(ValueError,'A编号回答'):
                validate(value,e)
            fact['refs']=[dict(event_id='r2',span_id='A1')]
            with self.assertRaisesRegex(ValueError,'A编号回答'):
                source_fact(value,dict(id='bad',text='本人设计问题',refs=[dict(event_id='r2',span_id='L4')],person_stage='test_design'),e)
            value['input_attributions'][0]['kind']='uncertain'
            unknown=source_fact(value,dict(id='unknown',text='问答归属未决',refs=[dict(event_id='r2',span_id='A1')],person_stage=None),e)
            self.assertEqual(unknown['subject'],'unknown')
        finally:e.close()

    def test_ordinary_tool_cannot_become_person_from_similar_question_text(self):
        e=self.scope(tool='Shell')
        try:
            self.assertEqual(e.inputs()['total'],0)
            e.dispatch('read',dict(event_id='r2'),'tool.json')
            refs=[dict(event_id='r2',span_id='L4')]
            with self.assertRaisesRegex(ValueError,'未对应引用事实'):
                validate_fact_support(dict(support=refs),[dict(id='p1',refs=refs)],e)
        finally:e.close()

    def test_reply_without_frozen_invocation_remains_tool(self):
        e=self.scope(paired=False)
        try:self.assertEqual(e.inputs()['total'],0)
        finally:e.close()

    def test_duplicate_call_id_is_not_unique_human_channel(self):
        e=self.scope(duplicate=True)
        try:self.assertEqual(e.inputs()['total'],0)
        finally:e.close()

    def test_unmatched_question_is_not_treated_as_user_answer(self):
        e=self.scope(reply_question='另一个问题？')
        try:self.assertEqual(e.inputs()['total'],0)
        finally:e.close()

    def test_old_frozen_scope_preserves_its_original_interpretation(self):
        e=self.scope(policy=None)
        try:
            self.assertEqual(e.inputs()['total'],0)
            self.assertNotIn('interaction_policy',e.manifest)
        finally:e.close()

    def test_actual_question_channel_change_cannot_be_reused_by_month(self):
        old=self.scope(policy=None)
        ids=list(old.allowed)
        freeze_records(Path(old.manifest['timeline']),self.root/'new','fixture',ids,interaction_policy=INTERACTION_POLICY)
        current=Evidence(self.root/'new')
        try:
            with self.assertRaisesRegex(ValueError,'来源解释已改变'):
                source_contract_compatibility(old,current)
        finally:old.close();current.close()

    def test_unchanged_ordinary_tool_interpretation_can_be_explicitly_proven_equivalent(self):
        old=self.scope(tool='Shell',policy=None)
        freeze_records(Path(old.manifest['timeline']),self.root/'new','fixture',list(old.allowed),interaction_policy=INTERACTION_POLICY)
        current=Evidence(self.root/'new')
        try:
            proof=source_contract_compatibility(old,current)
            self.assertEqual(proof['records'],2)
            self.assertIsNone(proof['old_policy']);self.assertEqual(proof['new_policy'],INTERACTION_POLICY)
            self.assertNotIn('interaction_policy',old.manifest)
        finally:old.close();current.close()


if __name__=='__main__':unittest.main()
