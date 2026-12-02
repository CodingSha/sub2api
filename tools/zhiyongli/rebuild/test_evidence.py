"""原文交付、跨范围、旧修订和主体误归必须在提交边界被拦截。"""
import base64
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from .analysis import stage,submit,validate,VERSION
from .evidence import Evidence,freeze,freeze_period
from .stream_source import build_index
from .timeline import build


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        original = self.root/'original'; original.mkdir()
        fields = ['1','fixture','session','1','scope','fixture','fixture@example.invalid',
                  '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                  base64.b64encode('只检查，不修改'.encode()).decode(),base64.b64encode('已经部署'.encode()).decode(),
                  'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']
        (original/'fixture.tsv').write_text('\t'.join(fields)+'\n')
        source = self.root/'source.sqlite'; timeline = self.root/'timeline.sqlite'; output = self.root/'result.json'
        build_index(original, source, output); build(source, timeline, output)
        manifest = freeze(timeline, self.root/'scope', 'fixture', 'session')
        self.evidence = Evidence(self.root/'scope')
        self.ids = list(self.evidence.aliases)

    def tearDown(self):
        self.evidence.close(); self.temporary.cleanup()

    def ref(self, event=0, quote='只检查', start=0):
        return dict(event_id=self.ids[event], start=start, end=start+len(quote), quote=quote)

    def value(self):
        ref = self.ref()
        return dict(version=VERSION,case_id=self.evidence.manifest['case_id'],
                    input_attributions=[dict(event_id=self.ids[0],kind='person_instruction',reason='指明允许动作与边界',refs=[ref])],
                    tasks=[dict(id='t1',title='检查',goal='检查问题',goal_state='observed',goal_refs=[ref],
                                process=[dict(id='p1',evidence_stage='current_instruction',subject='person_instruction',text='限定检查范围',refs=[ref])],
                                outcome='记录没有验证已部署',outcome_refs=[],limitations=['AI自报不证明实际部署'])],
                    judgments=[],limitations=[])

    def test_catalog_orders_request_before_its_response(self):
        rows = self.evidence.catalog()['records']
        self.assertEqual([r['protocol_role'] for r in rows], ['user','assistant'])
        self.assertTrue(all(r['occurred_at'] is None for r in rows))

    def test_input_context_includes_later_delivery_beyond_opening_reply(self):
        original=self.root/'original';path=original/'fixture.tsv'
        fields=path.read_text().strip().split('\t');fields[0]='2'
        fields[16]=base64.b64encode(json.dumps({'messages':[{'role':'assistant','content':'执行中'}]}).encode()).decode()
        fields[17]=base64.b64encode('最终交付已生成'.encode()).decode();fields[23]='2026-11-02 08:01:00+08'
        with path.open('a') as handle:handle.write('\t'.join(fields)+'\n')
        source=self.root/'later-source.sqlite';timeline=self.root/'later-timeline.sqlite';result=self.root/'later-result.json'
        build_index(original,source,result);build(source,timeline,result)
        scope=self.root/'later-scope';freeze(timeline,scope,'fixture','session');evidence=Evidence(scope)
        try:
            value=evidence.dispatch('input_contexts',{},'inputs.json')
            continuations=[row for row in value['records'] if row['relation']=='session_continuation']
            self.assertEqual(len(continuations),1)
            self.assertEqual(continuations[0]['spans'][0]['text'],'最终交付已生成')
            self.assertEqual(value['total_inputs'],1)
        finally:evidence.close()

    def test_task_facts_can_be_saved_in_bounded_steps(self):
        self.evidence.dispatch('window',{},'window.json');value=self.value();task=value['tasks'][0]
        stage('save_inputs',dict(items=value['input_attributions']),self.evidence)
        stage('save_task_header',{key:task[key] for key in ('id','title','goal','goal_state','goal_refs')},self.evidence)
        with self.assertRaisesRegex(ValueError,'分段提交完成'):
            stage('finish',dict(limitations=[]),self.evidence)
        stage('append_task_facts',dict(task_id=task['id'],facts=task['process']),self.evidence)
        stage('save_task_outcome',dict(task_id=task['id'],**{key:task[key] for key in ('outcome','outcome_refs','limitations')}),self.evidence)
        stage('finish',dict(limitations=[]),self.evidence)
        result=json.loads((self.root/'scope/submitted.json').read_text())
        self.assertEqual(result['tasks'],value['tasks'])

    def test_agent_feedback_cannot_be_labeled_as_person_feedback_response(self):
        self.evidence.dispatch('window',{},'window.json')
        value=self.value()
        value['tasks'][0]['process'].append(dict(
            id='p2', evidence_stage='feedback_response', subject='assistant_claim',
            text='助手反馈已经部署', refs=[self.ref(event=1, quote='已经部署')]))
        with self.assertRaisesRegex(ValueError,'AI或工具过程须声明agent_execution'):
            validate(value,self.evidence)

    def begin_source_fact_task(self,kind='person_instruction'):
        self.evidence.dispatch('window',{},'window.json')
        value=self.value();value['input_attributions'][0]['kind']=kind
        stage('save_inputs',dict(items=value['input_attributions']),self.evidence)
        task=value['tasks'][0]
        stage('save_task_header',{k:task[k] for k in ('id','title','goal','goal_state','goal_refs')},self.evidence)

    def test_new_fact_tool_derives_assistant_origin_without_model_actor_labels(self):
        self.begin_source_fact_task()
        fact=dict(id='p2',text='AI自报已经部署，尚未验证',refs=[self.ref(event=1,quote='已经部署')],person_stage=None)
        stage('append_fact_observations',dict(task_id='t1',facts=[fact]),self.evidence)
        saved=json.loads((self.root/'scope/staged.json').read_text())['value']['tasks'][0]['process'][0]
        self.assertEqual((saved['subject'],saved['evidence_stage']),('assistant_claim','agent_execution'))
        self.assertNotIn('subject',fact)

    def test_new_fact_tool_refuses_to_make_ai_output_a_person_choice(self):
        self.begin_source_fact_task()
        fact=dict(id='p2',text='本人确认部署',refs=[self.ref(event=1,quote='已经部署')],person_stage='result_decision')
        with self.assertRaisesRegex(ValueError,'不是本人输入'):
            stage('append_fact_observations',dict(task_id='t1',facts=[fact]),self.evidence)
        self.assertEqual(json.loads((self.root/'scope/staged.json').read_text())['value']['tasks'][0]['process'],[])

    def test_submitted_log_stays_material_and_cannot_prove_person_execution(self):
        self.begin_source_fact_task(kind='provided_material')
        fact=dict(id='p1',text='用户提供的文字材料',refs=[self.ref()],person_stage=None)
        stage('append_fact_observations',dict(task_id='t1',facts=[fact]),self.evidence)
        saved=json.loads((self.root/'scope/staged.json').read_text())['value']['tasks'][0]['process'][0]
        self.assertEqual((saved['subject'],saved['evidence_stage']),('submitted_material','provided_material'))
        with self.assertRaisesRegex(ValueError,'事实p2/引用r1.*提交材料不能'):
            stage('append_fact_observations',dict(task_id='t1',facts=[dict(fact,id='p2',person_stage='explicit_choice')]),self.evidence)

    def test_fact_primary_refs_cannot_mix_person_and_ai(self):
        self.begin_source_fact_task()
        fact=dict(id='p1',text='本人和AI的不同动作',refs=[self.ref(),self.ref(event=1,quote='已经部署')],person_stage=None)
        with self.assertRaisesRegex(ValueError,'不同主体'):
            stage('append_fact_observations',dict(task_id='t1',facts=[fact]),self.evidence)

    def test_user_protocol_tool_result_remains_tool_feedback(self):
        original=self.root/'original/fixture.tsv';columns=original.read_text().strip().split('\t')
        source=self.root/'tool-original';source.mkdir()
        columns[16]=base64.b64encode(json.dumps(dict(messages=[dict(role='user',content=[
            dict(type='tool_result',tool_use_id='call-1',content='工具成功'),dict(type='text',text='只检查，不修改')])])).encode()).decode()
        (source/'tool.tsv').write_text('\t'.join(columns)+'\n')
        build_index(source,self.root/'tool-source.sqlite',self.root/'tool-result.json')
        build(self.root/'tool-source.sqlite',self.root/'tool-timeline.sqlite',self.root/'tool-result.json')
        freeze(self.root/'tool-timeline.sqlite',self.root/'tool-scope','fixture','session')
        evidence=Evidence(self.root/'tool-scope')
        try:
            evidence.dispatch('window',{},'window.json')
            aliases={evidence._header(evidence._row(alias))['kind']:alias for alias in evidence.aliases}
            tool=aliases['tool_result']
            from .analysis import source_fact
            value=source_fact(dict(input_attributions=[]),dict(id='p1',text='真实工具反馈成功',
                refs=[dict(event_id=tool,quote='工具成功')],person_stage=None),evidence)
            self.assertEqual((value['subject'],value['evidence_stage']),('tool_feedback','agent_execution'))
        finally:evidence.close()

    def test_tool_feedback_cannot_use_user_transcribed_log(self):
        self.evidence.dispatch('window',{},'window.json')
        value=self.value()
        value['tasks'][0]['process'].append(dict(
            id='p2', evidence_stage='agent_execution', subject='tool_feedback',
            text='用户转述工具报错：数量不一致', refs=[self.ref(event=0, quote='只检查')]))
        with self.assertRaisesRegex(ValueError,'工具反馈须引用tool_result'):
            validate(value,self.evidence)

    def failed_fact_checkpoint(self,request_limit=4):
        self.evidence.dispatch('window',{},'window.json');value=self.value();task=value['tasks'][0]
        stage('save_inputs',dict(items=value['input_attributions']),self.evidence)
        stage('save_task_header',{key:task[key] for key in ('id','title','goal','goal_state','goal_refs')},self.evidence)
        stage('append_task_facts',dict(task_id='t1',facts=task['process']),self.evidence)
        parent=self.root/'scope'
        (parent/'run-state.json').write_text(json.dumps(dict(runtime='dsh',model='deepseek-v4.1-flash-local',requests=1,
            phase='process_evidence',state='provider_failure',request_limit=request_limit)))
        (parent/'llm-request-1.json').write_text('{"model":"deepseek-v4.1-flash-local"}')
        (parent/'llm-receipt-1.json').write_text('{"reason":{"kind":"error","failure":{"code":"MALFORMED_RESPONSE"}}}')
        (parent/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        return task

    def test_fact_resume_keeps_saved_facts_and_only_completes_outcome(self):
        from .resume import prepare,verify
        task=self.failed_fact_checkpoint();parent=self.root/'scope';original=(parent/'staged.json').read_bytes()
        budget=dict(case_id=self.evidence.manifest['case_id'],phase='process_evidence',max_requests=4,reason='合成续跑额度继承验证')
        (parent/'execution-budget.json').write_text(json.dumps(budget))
        destination=self.root/'resumed';note=prepare(parent,destination,'已知坏JSON后继续尚未提交的结果')
        self.assertEqual(note['cumulative_requests'],1);self.assertEqual(note['resume_count'],1)
        self.assertEqual(json.loads((destination/'execution-budget.json').read_text()),budget)
        evidence=Evidence(destination)
        try:
            progress=evidence.dispatch('progress',{},'resume-progress.json')['saved_progress']
            self.assertEqual(len(progress['value']['tasks'][0]['process']),1)
            self.assertFalse(progress['task_completion']['t1'])
            stage('save_task_outcome',dict(task_id='t1',**{key:task[key] for key in ('outcome','outcome_refs','limitations')}),evidence)
            stage('finish',dict(limitations=[]),evidence)
            saved=json.loads((destination/'submitted.json').read_text())
            self.assertEqual(saved['tasks'][0]['process'],task['process'])
            self.assertEqual((parent/'staged.json').read_bytes(),original)
            verify(destination)
        finally:evidence.close()

    def test_fact_resume_cannot_reset_exhausted_request_budget(self):
        from .resume import prepare
        self.failed_fact_checkpoint(request_limit=1)
        with self.assertRaisesRegex(ValueError,'累计请求预算已耗尽'):
            prepare(self.root/'scope',self.root/'forbidden-resume','不能通过新目录重置预算')
        self.assertFalse((self.root/'forbidden-resume').exists())

    def test_explicit_research_budget_revision_keeps_old_usage_and_allows_only_once(self):
        import hashlib
        from .resume import prepare
        self.failed_fact_checkpoint(request_limit=1);parent=self.root/'scope'
        budget=dict(case_id=self.evidence.manifest['case_id'],phase='process_evidence',max_requests=1,reason='合成研究上限')
        raw=json.dumps(budget).encode();(parent/'execution-budget.json').write_bytes(raw)
        state=json.loads((parent/'run-state.json').read_text());state.update(state='budget_exhausted',
            execution_budget_sha256=hashlib.sha256(raw).hexdigest())
        (parent/'run-state.json').write_text(json.dumps(state))
        (parent/'llm-receipt-1.json').write_text('{"reason":{"kind":"tool-calls"}}')
        destination=self.root/'research-revision'
        note=prepare(parent,destination,'显式校准工程额度，已有请求不清零',research_request_limit=2)
        self.assertEqual(note['cumulative_requests'],1);self.assertEqual(note['budget_revision_count'],1)
        self.assertEqual(json.loads((destination/'execution-budget.json').read_text())['max_requests'],2)
        self.assertEqual(json.loads((parent/'execution-budget.json').read_text())['max_requests'],1)
        child_state=dict(state,requests=1,cumulative_requests=2,request_limit=2)
        (destination/'run-state.json').write_text(json.dumps(child_state))
        (destination/'llm-request-1.json').write_text('{"model":"deepseek-v4.1-flash-local"}')
        (destination/'llm-receipt-1.json').write_text('{"reason":{"kind":"tool-calls"}}')
        (destination/'implementation-manifest.json').write_text('{"files":{"fixture":"fixture"}}')
        with self.assertRaisesRegex(ValueError,'只接受一次'):
            prepare(destination,self.root/'second-revision','不得重复增额',research_request_limit=3)

    def test_catalog_does_not_prove_text_was_read(self):
        self.evidence.dispatch('catalog', {}, 'catalog.json')
        with self.assertRaisesRegex(ValueError, '实际交付'):
            self.evidence.cite(self.ref())

    def test_citation_reuses_parsed_receipts_but_rechecks_changed_files(self):
        from unittest.mock import patch
        self.evidence.dispatch('window', {}, 'window.json')
        original=Path.read_text;reads=[]
        def tracked(path,*args,**kwargs):
            if path.parent.name=='reads':reads.append(path)
            return original(path,*args,**kwargs)
        with patch.object(Path,'read_text',tracked):
            self.evidence.cite(self.ref());count=len(reads)
            for _ in range(10):self.evidence.cite(self.ref())
            self.assertEqual(len(reads),count)
        path=next((self.root/'scope/reads').glob('*.json'))
        proof=json.loads(path.read_text());proof['result_sha256']='0'*64
        path.write_text(json.dumps(proof))
        with self.assertRaisesRegex(ValueError,'签名'):self.evidence.cite(self.ref())

    def test_citation_cache_obeys_actual_exposure_and_case_identity(self):
        from .inventory import save
        from .timeline import digest
        directory=self.root/'scope';result=self.evidence.dispatch('window',{},'window.json')
        save(directory/'execution-policy.json',dict(require_model_exposure=True))
        with self.assertRaisesRegex(ValueError,'实际交付'):self.evidence.cite(self.ref())
        save(directory/'exposures/1.json',dict(case_id='other-case',result_sha256=[digest(result)]))
        with self.assertRaisesRegex(ValueError,'实际交付'):self.evidence.cite(self.ref())
        save(directory/'exposures/1.json',dict(case_id=self.evidence.manifest['case_id'],result_sha256=[digest(result)]))
        self.assertEqual(self.evidence.cite(self.ref())['quote'],'只检查')

    def test_search_exposes_literal_source_not_a_generated_summary(self):
        result=self.evidence.dispatch('search',dict(terms=['不修改'],limit=1),'search.json')
        self.assertEqual(result['records'][0]['search_hit']['text'],'不修改')
        self.assertEqual(self.evidence.cite(dict(event_id='r1',quote='不修改'))['source']['pointer'],'')
        self.assertTrue(self.evidence.coverage()['records'][0]['full_text_exposed'])
        self.assertEqual(self.evidence.coverage()['records'][1]['exposed_chars'],0)
        no_hit=self.evidence.dispatch('search',dict(terms=['.*']),'literal.json')
        self.assertEqual(no_hit['records'],[])

    def test_scalar_input_bound_errors_also_consume_the_correction_limit(self):
        self.evidence.dispatch('window',{},'read.json')
        row=self.value()['input_attributions'][0];row['refs']*=3
        for _ in range(2):
            with self.assertRaisesRegex(ValueError,'数组超出范围'):stage('save_input',row,self.evidence)
        self.assertTrue((self.root/'scope/review-required.json').exists())
        self.assertFalse((self.root/'scope/staged.json').exists())

    def test_sampled_delivery_can_correct_errors_without_saving_invalid_facts(self):
        self.evidence.manifest['sampling']={'version':'zhiyongli-representative-process-sampling-20261129.2'}
        self.evidence.dispatch('window',{},'read.json')
        row=self.value()['input_attributions'][0]
        invalid=dict(row,refs=row['refs']*3)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError,'数组超出范围'):stage('save_input',invalid,self.evidence)
        self.assertFalse((self.root/'scope/review-required.json').exists())
        self.assertFalse((self.root/'scope/staged.json').exists())
        stage('save_input',row,self.evidence)
        saved=json.loads((self.root/'scope/staged.json').read_text())
        self.assertEqual(len(saved['value']['input_attributions']),1)
        for _ in range(4):
            with self.assertRaisesRegex(ValueError,'数组超出范围'):stage('save_input',invalid,self.evidence)
        self.assertTrue((self.root/'scope/review-required.json').exists())
        self.assertEqual(json.loads((self.root/'scope/staged.json').read_text()),saved)

    def test_context_boundary_can_resume_only_saved_progress_with_remaining_budget(self):
        from .resume import prepare,verify
        self.failed_fact_checkpoint();parent=self.root/'scope'
        state=json.loads((parent/'run-state.json').read_text());state['state']='context_budget_exhausted'
        (parent/'run-state.json').write_text(json.dumps(state))
        boundary=dict(request_sent=False,available_output_tokens=1,reserved_output_tokens=4096)
        (parent/'context-boundary.json').write_text(json.dumps(boundary))
        destination=self.root/'context-resumed';note=prepare(parent,destination,'在未发送下一请求的上下文边界继续')
        self.assertEqual(note['cumulative_requests'],1)
        self.assertIn('context-boundary.json',note['files']);verify(destination)

    def test_unread_tail_cannot_be_cited(self):
        self.evidence.dispatch('read', dict(event_id=self.ids[0],start=0,max_chars=3), 'partial.json')
        self.assertEqual(self.evidence.cite(self.ref())['quote'], '只检查')
        with self.assertRaisesRegex(ValueError, '实际交付'):
            self.evidence.cite(self.ref(quote='不修改',start=4))
        with self.assertRaisesRegex(ValueError, '逐字一致'):
            self.evidence.cite(dict(self.ref(),quote='只阅读'))

    def test_partial_line_cannot_impersonate_full_line(self):
        first=self.evidence.dispatch('read',dict(event_id='r1',start=0,max_chars=3),'partial-line.json')
        span=first['spans'][0]
        self.assertEqual(span['span_id'],'L1.0-3')
        with self.assertRaisesRegex(ValueError,'可用行号'):
            self.evidence.cite(dict(event_id='r1',span_id='L1'))
        self.assertEqual(self.evidence.cite(dict(event_id='r1',span_id=span['span_id']))['quote'],'只检查')
        self.evidence.dispatch('read',dict(event_id='r1',start=0,max_chars=100),'full-line.json')
        proof=self.evidence.cite(dict(event_id='r1',span_id='L1'))
        self.assertEqual(proof['quote'],'只检查，不修改')
        self.assertEqual((proof['start'],proof['end']),(0,7))

    def test_quote_coordinates_are_calculated_from_unique_read_text(self):
        self.evidence.dispatch('window', {}, 'window.json')
        citation=self.evidence.cite(dict(event_id='r1',quote='不修改'))
        self.assertEqual((citation['start'],citation['end']),(4,7))
        self.assertEqual(citation['event_id'],self.evidence.aliases['r1'])
        with self.assertRaisesRegex(ValueError,'唯一逐字'):
            self.evidence.cite(dict(event_id='r1',quote='不阅读'))

    def test_metadata_observation_cannot_replace_user_text(self):
        self.evidence.dispatch('catalog', {}, 'catalog.json')
        self.assertEqual(self.evidence.cite(dict(event_id='r1',observation='occurrence'))['record_alias'],'r1')
        with self.assertRaisesRegex(ValueError,'真实记录'):
            self.evidence.cite(dict(event_id='r1',observation='empty_content'))

    def test_runtime_must_expose_tool_result_before_citing_it(self):
        scope=self.root/'scope'
        (scope/'execution-policy.json').write_text('{"require_model_exposure":true}')
        self.evidence.dispatch('window', {}, 'window.json')
        with self.assertRaisesRegex(ValueError,'实际交付'):
            self.evidence.cite(self.ref())
        receipt=json.loads((scope/'reads/window.json').read_text())
        (scope/'exposures').mkdir()
        (scope/'exposures/request-3.json').write_text(json.dumps(dict(case_id=self.evidence.manifest['case_id'],
            result_sha256=[receipt['result_sha256']])))
        self.assertEqual(self.evidence.cite(self.ref())['quote'],'只检查')

    def test_selected_range_does_not_force_full_event_before_next_record(self):
        result=self.evidence.dispatch('batch',dict(requests=[dict(event_id='r1',start=0,max_chars=3),
            dict(event_id='r2',start=0,max_chars=4)]),'batch.json')
        self.assertEqual([p['event_id'] for p in result['records']],['r1','r2'])
        self.assertEqual(result['next_requests'],[])
        coverage=self.evidence.coverage()['records']
        self.assertEqual(coverage[0]['exposed_chars'],3)
        self.assertFalse(coverage[0]['full_text_exposed'])
        self.assertTrue(coverage[1]['full_text_exposed'])

    def test_span_id_is_bound_to_actual_delivered_record(self):
        result=self.evidence.dispatch('read',dict(event_id='r1',start=0,max_chars=3),'part.json')
        span=result['spans'][0]['span_id']
        citation=self.evidence.cite(dict(event_id='r1',span_id=span))
        self.assertEqual(citation['quote'],'只检查')
        self.assertEqual(citation['offset_unit'],'unicode_codepoints')
        with self.assertRaisesRegex(ValueError,'片段编号'):
            self.evidence.cite(dict(event_id='r2',span_id=span))

    def test_input_contexts_attach_only_the_actual_paired_response(self):
        result=self.evidence.dispatch('input_contexts',{},'contexts.json')
        self.assertEqual([p['event_id'] for p in result['records']],['r1','r2'])
        self.assertIsNone(result['next_cursor'])
        self.assertEqual(result['records'][0]['context_request_row'],result['records'][1]['context_request_row'])
        ref=dict(event_id='r1',span_id=result['records'][0]['spans'][0]['span_id'])
        self.assertEqual(self.evidence.cite(ref)['quote'],'只检查，不修改')

    def test_page_cannot_be_skipped_before_all_delivered_inputs_are_attributed(self):
        (self.root/'scope/execution-policy.json').write_text('{"require_page_attribution":true}')
        result=self.evidence.dispatch('input_contexts',{},'page-0.json')
        self.assertEqual(result['input_event_ids'],['r1'])
        self.assertEqual(self.evidence.pending_input_attributions(),['r1'])
        with self.assertRaisesRegex(ValueError,'候选输入未处置.*r1'):
            self.evidence.dispatch('input_contexts',dict(cursor=1),'page-1.json')
        task=self.value()['tasks'][0]
        with self.assertRaisesRegex(ValueError,'候选输入未处置'):
            stage('save_task_header',{key:task[key] for key in ('id','title','goal','goal_state','goal_refs')},self.evidence)
        result=stage('save_input',self.value()['input_attributions'][0],self.evidence)
        self.assertEqual(result['pending_input_ids'],[])
        self.evidence.dispatch('input_contexts',dict(cursor=1),'page-1.json')
        stage('save_task_header',{key:task[key] for key in ('id','title','goal','goal_state','goal_refs')},self.evidence)

    def test_period_excludes_service_call_and_does_not_link_other_session_call_id(self):
        fields=(self.root/'original/fixture.tsv').read_text().rstrip('\n').split('\t')
        fields[16]=base64.b64encode(json.dumps({'audit_events':[dict(kind='tool_call',text='Call ID: call_0\n\n合成工具')]}).encode()).decode()
        other=fields.copy();other[0]='2';other[1]='background';other[2]='another-session';other[7]='179'
        original=self.root/'period-source';original.mkdir()
        (original/'fixture.tsv').write_text('\t'.join(fields)+'\n'+'\t'.join(other)+'\n')
        source=self.root/'period.sqlite';timeline=self.root/'period-timeline.sqlite';result=self.root/'period.json'
        build_index(original,source,result);build(source,timeline,result)
        args=(timeline,source,self.root/'personal','fixture','2026-11-02T00:00:00+08:00','2026-11-09T00:00:00+08:00')
        personal=freeze_period(*args,[179,230])
        self.assertEqual(personal['period']['excluded_request_count'],1)
        self.assertEqual(len(personal['records']),2)
        all_rows=freeze_period(timeline,source,self.root/'all-period','fixture',args[4],args[5],[230])
        self.assertEqual(len(all_rows['records']),4)
        reader=Evidence(self.root/'all-period')
        try:self.assertEqual(len(reader.related('r1')['records']),2)
        finally:reader.close()
        with sqlite3.connect(source) as db:self.assertEqual(db.execute('SELECT count(*) FROM requests').fetchone()[0],2)

    def test_edges_leave_middle_unread_and_adjacent_reads_cover_boundary(self):
        self.evidence.dispatch('edges',dict(event_id='r1',max_chars=1),'edges.json')
        self.assertEqual(self.evidence.coverage()['records'][0]['exposed_chars'],2)
        with self.assertRaisesRegex(ValueError,'实际交付'):
            self.evidence.cite(dict(event_id='r1',quote='检查，不'))
        self.evidence.dispatch('read',dict(event_id='r1',start=0,max_chars=3),'first.json')
        self.evidence.dispatch('read',dict(event_id='r1',start=3,max_chars=4),'second.json')
        self.assertEqual(self.evidence.cite(dict(event_id='r1',quote='检查，不'))['quote'],'检查，不')

    def test_failed_submission_has_only_one_correction_before_review(self):
        self.evidence.dispatch('window', {}, 'window.json')
        invalid = self.value(); invalid['score'] = 100
        for attempt in range(2):
            with self.assertRaises(ValueError):submit(invalid,self.evidence)
        self.assertTrue((self.root/'scope/review-required.json').exists())
        with self.assertRaisesRegex(ValueError,'待复核'):
            submit(self.value(),self.evidence)

    def test_staged_process_is_assembled_without_resending_full_report(self):
        self.evidence.dispatch('window',{},'window.json')
        value=self.value()
        stage('save_inputs',dict(items=value['input_attributions']),self.evidence)
        stage('save_task',dict(task=value['tasks'][0]),self.evidence)
        result=stage('finish',dict(limitations=value['limitations']),self.evidence)
        self.assertEqual(result['structural_validation'],'passed')
        self.assertEqual(json.loads((self.root/'scope/submitted.json').read_text()),value)
        self.assertTrue((self.root/'scope/citations.json').exists())
        with self.assertRaisesRegex(ValueError,'已完成'):
            stage('save_inputs',dict(items=value['input_attributions']),self.evidence)

    def test_ai_question_alone_does_not_prove_user_responsibility(self):
        self.evidence.dispatch('window', {}, 'window.json')
        value=self.value()
        value['judgments']=[dict(id='b1',task_id='t1',item_code='P2',need='需要上下文',behavior='信息不足',
            reason='不能仅从AI追问推断',effect='shortfall',support=[self.ref()],counter=[],
            responsibility=dict(knowable='当时可知',controllable='当时可控',alternative='可补充',impact='多一次澄清',
                                refs=[self.ref(1,'已经部署')]),limitations=[])]
        with self.assertRaisesRegex(ValueError,'本人明确决定'):
            validate(value,self.evidence)

    def test_scope_cannot_cross_user_or_reuse_stale_revision(self):
        with self.assertRaisesRegex(ValueError, '冻结人员'):
            self.evidence.read('outside')
        with sqlite3.connect(self.root/'timeline.sqlite') as db:
            db.execute('UPDATE events SET active=0 WHERE id=?', (self.evidence.aliases[self.ids[0]],))
        with self.assertRaisesRegex(ValueError, '修订'):
            self.evidence.read(self.ids[0])

    def test_submission_requires_all_candidate_inputs_and_correct_role(self):
        self.evidence.dispatch('window', {}, 'window.json')
        value = self.value()
        self.assertEqual(validate(value,self.evidence)['structural_validation'], 'passed')
        missing = copy.deepcopy(value); missing['input_attributions'] = []
        with self.assertRaisesRegex(ValueError, '逐条处置'):
            validate(missing,self.evidence)
        misattributed = copy.deepcopy(value)
        misattributed['tasks'][0]['process'][0] = dict(id='p1',evidence_stage='current_instruction',subject='person_instruction',text='部署完成',
                                                     refs=[self.ref(1,'已经部署')])
        with self.assertRaisesRegex(ValueError, '本人决定'):
            validate(misattributed,self.evidence)
        extended = dict(value,score=100)
        with self.assertRaisesRegex(ValueError, '结构字段'):
            validate(extended,self.evidence)


if __name__ == '__main__':unittest.main()
