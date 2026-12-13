"""完整证据封装的拒绝边界；合成材料不作为模型语义或生产验收。"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.zhiyongli import candidate_release_evidence as release
from tools.zhiyongli.rebuild import candidate_protocol as protocol, test_candidate as candidate_fixtures
from tools.zhiyongli.rebuild.evidence import Evidence
from tools.zhiyongli.rebuild.inventory import save, file_fingerprint
from tools.zhiyongli.rebuild.timeline import digest


class ReviewedEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = candidate_fixtures.CandidateTests('runTest'); self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def complete(self):
        review = self.fixture.make_review(); self.fixture.complete_review(review)
        return review

    def native_initial(self,named=False):
        from tools.zhiyongli.rebuild.candidate_agent import dispatch
        from tools.zhiyongli.rebuild.test_candidate_decision import worksheet
        f=self.fixture;f.freeze();observations=[]
        for index in [1,2,3]:
            value=f.observation('P1',index);value.pop('state');value.pop('level');value.pop('task_id')
            decision=worksheet('P1'+str(index))
            decision.update(scope_refs=[f.reference],behavior_refs=[f.reference])
            decision['requirements'][0]['support_refs']=[f.reference]
            observations.append(dict(value,decision=decision))
        args=dict(task_id='t1',items=[dict(item_code='P1',observations=observations,capability_cases=[])])
        if named:
            from tools.zhiyongli.rebuild import candidate_grading
            helper=f.directory/'implementation/tools/zhiyongli/rebuild/candidate_grading.py'
            helper.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(candidate_grading.__file__,helper)
            arguments=dict(task_id='t1',**{row['facet_code']:{key:value for key,value in row.items() if key!='facet_code'} for row in observations})
            name='save_quality_P1'
            if named=='stable':
                arguments=dict(task_id='t1',item_code='P1',
                               **{'criterion_'+str(n):arguments['P1'+str(n)] for n in (1,2,3)})
                name='save_task_quality'
            dispatch(f.directory,'named_quality_item',dict(tool_name=name,arguments=arguments))
            call=dict(type='toolCall',id='synthetic-quality-call',name=name,arguments=arguments)
        else:
            dispatch(f.directory,'compact_quality_batch',args)
            call=dict(type='toolCall',id='synthetic-quality-call',name='save_quality_batch',arguments=args)
        save(f.directory/'response-1.json',dict(content=[call]))
        event=dict(type='tool_execution_end',toolCallId=call['id'],toolName=call['name'],isError=False)
        (f.directory/'events.ndjson').write_text(json.dumps(event)+'\n')
        rows=[dict(directory=str(f.directory.resolve()),phase='candidate_assessment',context_id=digest(str(f.directory.resolve())),requests=1)]
        return rows,protocol.load(f.directory/'task-agent-staged.json')

    def test_unicode_separators_in_source_event_do_not_break_or_relax_native_binding(self):
        rows,saved=self.native_initial();path=self.fixture.directory/'events.ndjson'
        event=json.loads(path.read_text());event['details']=dict(source='原文\u0085NEL\u2028LS\u2029PS😀')
        path.write_text(json.dumps(event,ensure_ascii=False)+'\n');before=path.read_bytes()
        evidence=Evidence(self.fixture.directory)
        try:
            release.verify_initial_quality_calls(rows,saved,evidence,{})
            self.assertEqual(path.read_bytes(),before)
            event['isError']=True;path.write_text(json.dumps(event,ensure_ascii=False)+'\n')
            with self.assertRaises(ValueError):release.verify_initial_quality_calls(rows,saved,evidence,{})
        finally:evidence.close()

    def test_fixed_item_calls_bind_original_field_judgments_and_cannot_be_relabeled(self):
        rows,saved=self.native_initial(named=True)
        self.assertEqual(release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{}),3)
        file=self.fixture.directory/'response-1.json';response=protocol.load(file)
        response['content'][0]['name']='save_quality_P2';save(file,response)
        event=json.loads((self.fixture.directory/'events.ndjson').read_text());event['toolName']='save_quality_P2'
        (self.fixture.directory/'events.ndjson').write_text(json.dumps(event)+'\n')
        with self.assertRaises(ValueError):release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})

    def test_fixed_item_calls_reject_a_changed_normalizer_even_with_original_judgments(self):
        rows,saved=self.native_initial(named=True)
        helper=self.fixture.directory/'implementation/tools/zhiyongli/rebuild/candidate_grading.py'
        helper.write_text(helper.read_text()+'\n# 合成篡改，不修改真实执行文件\n')
        with self.assertRaisesRegex(ValueError,'原执行快照不一致'):
            release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})

    def test_stable_item_calls_bind_original_item_and_all_three_fields(self):
        rows,saved=self.native_initial(named='stable')
        self.assertEqual(release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{}),3)
        file=self.fixture.directory/'response-1.json';original=protocol.load(file)
        for mutate in [lambda a:a.update(item_code='P2'),lambda a:a.pop('criterion_2'),
                       lambda a:a['criterion_3']['decision'].update(applicability_reason='事后改写')]:
            changed=deepcopy(original);mutate(changed['content'][0]['arguments']);save(file,changed)
            with self.assertRaises(ValueError):release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})

    def test_initial_calls_bind_original_decisions_and_successful_execution(self):
        rows,saved=self.native_initial();files={}
        self.assertEqual(release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,files),3)
        self.assertIn(str((self.fixture.directory/'events.ndjson').resolve()),files)
        changed=deepcopy(saved)
        changed['items'][0]['quality_score']['observations'][0]['decision']['applicability_reason']='事后改写且重新签名'
        with self.assertRaisesRegex(ValueError,'原始模型提交不一致'):
            release.verify_initial_quality_calls(rows,changed,self.fixture.evidence,{})
        events=self.fixture.directory/'events.ndjson';event=json.loads(events.read_text());event['isError']=True
        events.write_text(json.dumps(event)+'\n')
        with self.assertRaisesRegex(ValueError,'原始模型提交不一致'):
            release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})

    def test_initial_cannot_borrow_another_context_or_add_an_unsubmitted_case(self):
        rows,saved=self.native_initial()
        with self.assertRaisesRegex(ValueError,'原判断会话实际交付'):
            release.verify_initial_quality_calls([dict(rows[0],context_id='0'*64)],saved,self.fixture.evidence,{})
        changed=deepcopy(saved);changed['items'][0]['efficiency_cases']=[dict(id='forged-case')]
        with self.assertRaisesRegex(ValueError,'原始模型提交不一致'):
            release.verify_initial_quality_calls(rows,changed,self.fixture.evidence,{})

    def test_initial_missing_execution_end_or_native_submission_is_rejected(self):
        rows,saved=self.native_initial();events=self.fixture.directory/'events.ndjson';events.write_text('')
        with self.assertRaisesRegex(ValueError,'实际成功执行记录'):
            release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})
        save(self.fixture.directory/'response-1.json',dict(content=[]))
        with self.assertRaisesRegex(ValueError,'原始模型提交不一致'):
            release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})

    def test_initial_e2_only_inherits_the_previously_submitted_e1_case(self):
        from tools.zhiyongli.rebuild.test_candidate_decision import worksheet
        rows,saved=self.native_initial();template=saved['items'][0];items=[];calls=[]
        case=dict(id='synthetic-case',task_id='t1',trigger_refs=[self.fixture.reference],
                  definition_refs=[],execution_refs=[self.fixture.reference],steps=[])
        for code in ['E1','E2']:
            item=deepcopy(template);item['item_code']=code;observations=[]
            for index,observation in enumerate(item['quality_score']['observations'],1):
                observation['facet_code']=code+str(index);decision=worksheet(observation['facet_code'])
                decision.update(scope_refs=[self.fixture.reference],behavior_refs=[self.fixture.reference])
                decision['requirements'][0]['support_refs']=[self.fixture.reference]
                if observation['facet_code'] in {'E13','E23'}:
                    decision['requirements'].append(dict(condition='合成任务要求执行前确认目标范围',need_basis='user_requirement',
                        assessment='met',support_refs=[self.fixture.reference],explanation='仅验证原始调用绑定，不代表实际语义正确'))
                observation['decision']=decision
                observations.append({key:deepcopy(observation[key]) for key in release.QUALITY_FIELDS if key!='task_id'})
            item['efficiency_cases']=[deepcopy(case)];items.append(item)
            trigger=saved['analysis']['tasks'][0]['process'][0]['id']
            calls.append(dict(item_code=code,observations=observations,capability_cases=[dict(id=case['id'],trigger_fact_ids=[trigger],
                definition_fact_ids=[],execution_fact_ids=[trigger],steps=[])] if code=='E1' else []))
        saved['items']=items
        response=protocol.load(self.fixture.directory/'response-1.json')
        response['content'][0]['arguments']['items']=calls
        save(self.fixture.directory/'response-1.json',response)
        # 此处只隔离测试既有案例继承分支，不把合成能力内容视为语义正例。
        with patch('tools.zhiyongli.rebuild.quality_agent.capability',return_value=case):
            self.assertEqual(release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{}),6)
            saved['items'][1]['efficiency_cases'][0]['id']='never-submitted'
            with self.assertRaisesRegex(ValueError,'原始模型提交不一致'):
                release.verify_initial_quality_calls(rows,saved,self.fixture.evidence,{})

    def test_fact_revision_requires_original_call_and_preceding_model_delivery(self):
        f=self.fixture;f.group()
        protocol.dispatch(f.directory,'dispositions',dict(items=[f.disposition()]))
        before=protocol.load(f.directory/'task-agent-staged.json')['analysis']['tasks'][0]['process'][0]
        args=dict(task_id='t1',fact_id=before['id'],expected_fact_sha256=digest(before),
            replacement=dict(id=before['id'],text='合成留痕更正',refs=[f.reference],person_stage='current_instruction'),
            reason='工程测试的事实更正',correction_refs=[f.reference])
        from tools.zhiyongli.rebuild.candidate_agent import dispatch
        dispatch(f.directory,'revise_fact',args)
        saved=protocol.load(f.directory/'task-agent-staged.json')
        row=dict(directory=str(f.directory.resolve()),context_id=digest(str(f.directory.resolve())),phase='candidate_assessment',requests=2)
        call=dict(type='toolCall',id='revision-1',name='revise_unscored_fact',arguments=args)
        save(f.directory/'response-1.json',dict(content=[call]));save(f.directory/'response-2.json',dict(content=[]))
        read=next(protocol.load(p)['result'] for p in (f.directory/'reads').glob('candidate-task_context-*.json'))
        first=dict(payload=dict(messages=[dict(role='tool',tool_call_id='read-1',content=json.dumps(read))]))
        save(f.directory/'request-1.json',first)
        save(f.directory/'request-2.json',dict(payload=dict(messages=[dict(role='tool',tool_call_id='revision-1',
            content=json.dumps(dict(state='unscored_fact_revised')))])))
        release.verify_fact_revision_calls([row],saved,f.evidence)
        removed=deepcopy(saved);removed['fact_revisions']=[]
        with self.assertRaisesRegex(ValueError,'工具调用不一致'):
            release.verify_fact_revision_calls([row],removed,f.evidence)
        save(f.directory/'request-1.json',dict(payload=dict(messages=[])))
        with self.assertRaisesRegex(ValueError,'调用前实际交付'):
            release.verify_fact_revision_calls([row],saved,f.evidence)

    def test_original_judgment_delivery_survives_directory_rotation(self):
        review = self.complete(); restored = self.fixture.root/'restored-proof'
        shutil.copytree(review, restored); reader = Evidence(restored)
        try:
            pages = release.delivered_pages(restored, reader)
            for finding in protocol.load(restored/'candidate-review-staged.json').values():
                target = pages[(finding['judgment_context_id'], finding['target_id'])]
                release.verify_delivery(reader, finding, target['required_sources'])
        finally:
            reader.close()

    def test_changed_judgment_context_cannot_borrow_other_context_reading(self):
        review = self.complete(); reader = Evidence(review)
        try:
            pages = release.delivered_pages(review, reader)
            finding = next(iter(protocol.load(review/'candidate-review-staged.json').values()))
            required = pages[(finding['judgment_context_id'], finding['target_id'])]['required_sources']
            finding['judgment_context_id'] = '0'*64
            with self.assertRaisesRegex(ValueError, '原判断会话'):
                release.verify_delivery(reader, finding, required)
        finally:
            reader.close()

    def test_review_material_rejects_score_leaks_and_forged_reference_selectors(self):
        from tools.zhiyongli.rebuild.candidate_review import expand_materials
        review=self.complete()
        path=next(path for path in (review/'reads').glob('candidate-task_context-*.json')
                  if any(row['kind']=='observation' for row in protocol.load(path)['result'].get('targets',[])))
        original=protocol.load(path)
        for change in ('score','missing_selectors','forged_selectors'):
            with self.subTest(change=change):
                proof=deepcopy(original);targets=expand_materials(proof['result'])
                material=next(row['material'] for row in targets if row['kind']=='observation')
                if change=='score':material['level']=3
                elif change=='missing_selectors':material.pop('reference_selectors')
                else:material['reference_selectors']={}
                proof['result']['targets']=targets;proof['result']['material_shared']={}
                proof['result_sha256']=digest(proof['result']);save(path,proof)
                self.fixture.expose(review,proof['result']);reader=Evidence(review)
                try:
                    with self.assertRaisesRegex(ValueError,'初评结果|引用索引'):
                        release.delivered_pages(review,reader)
                finally:reader.close()
        save(path,original)

    def test_signed_page_with_initial_grade_is_rejected(self):
        review = self.complete()
        for path in (review/'reads').glob('candidate-task_context-*.json'):
            proof = protocol.load(path)
            target = next((row for row in proof['result'].get('targets', []) if row['kind'] == 'observation'), None)
            if target is not None:
                target['material']['level'] = 3
                proof['result_sha256'] = digest(proof['result']); save(path, proof)
                self.fixture.expose(review, proof['result']); break
        else:
            self.fail('合成材料必须包含判据目标')
        reader = Evidence(review)
        try:
            with self.assertRaisesRegex(ValueError, '混入初评'):
                release.delivered_pages(review, reader)
        finally:
            reader.close()

    def test_model_submission_is_bound_to_actual_phase_and_context(self):
        directory = self.fixture.root/'native-submit'; directory.mkdir()
        finding = dict(target_id='group:g1', verdict='supported', decision=None, reason='合成提交', refs=[])
        save(directory/'response-1.json', dict(content=[dict(type='toolCall', name='save_review_page',
                                                           arguments=dict(findings=[finding], next_cursor=None))]))
        row = dict(directory=str(directory.resolve()), context_id=digest(str(directory.resolve())), phase='candidate_independent_review', requests=1)
        calls = release.model_findings([row])
        self.assertEqual(calls[(row['context_id'], digest(finding))], finding)
        changed = deepcopy(finding); changed['reason'] = '事后改写'
        self.assertNotIn((row['context_id'], digest(changed)), calls)
        self.assertEqual(release.model_findings([dict(row, phase='candidate_assessment')]), {})

    def test_exposure_claim_requires_actual_request_body_in_same_context(self):
        review = self.complete(); reader = Evidence(review)
        row = dict(directory=str(review.resolve()), context_id=digest(str(review.resolve())), phase='candidate_independent_review', requests=1)
        payload = dict(messages=[dict(role='tool', content='{"unrelated":true}')])
        save(review/'request-1.json', dict(payload=payload))
        try:
            with self.assertRaisesRegex(ValueError, '实际模型请求正文'):
                release.verify_model_delivery(review, reader, release.model_deliveries([row]))
            payload['messages'] = [dict(role='tool', content=json.dumps(protocol.load(path)['result']))
                                   for path in (review/'reads').glob('*.json')]
            save(review/'request-1.json', dict(payload=payload))
            release.verify_model_delivery(review, reader, release.model_deliveries([row]))
            row['context_id'] = '0'*64
            with self.assertRaisesRegex(ValueError, '实际模型请求正文'):
                release.verify_model_delivery(review, reader, release.model_deliveries([row]))
        finally:
            reader.close()

    def test_metadata_overview_does_not_grant_unbound_source_reading(self):
        f=self.fixture;f.freeze();reader=f.evidence
        result=dict(records=[],summary='合成目录，不含原文')
        proof=dict(input=dict(case_id=reader.manifest['case_id'],operation='task_overview'),
                   result=result,result_sha256=digest(result))
        save(f.directory/'reads/synthetic-overview.json',proof);f.expose(f.directory,result)
        hashes={protocol.load(p)['result_sha256'] for p in (f.directory/'reads').glob('*.json')}
        delivered={digest(str(f.directory.resolve())):hashes}
        with self.assertRaisesRegex(ValueError,'实际模型请求正文'):
            release.verify_model_delivery(f.directory,reader,{})
        for operation in ('task_overview','task_progress'):
            proof['input']['operation']=operation
            save(f.directory/'reads/synthetic-overview.json',proof)
            release.verify_model_delivery(f.directory,reader,delivered)
        proof['result']=dict(result,items=[dict(score=85.0)])
        proof['result_sha256']=digest(proof['result'])
        save(f.directory/'reads/synthetic-overview.json',proof);f.expose(f.directory,proof['result'])
        hashes.add(digest(dict(result,items=[dict(score=85)])))
        release.verify_model_delivery(f.directory,reader,delivered)
        with self.assertRaisesRegex(ValueError,'实际模型请求正文'):
            release.verify_model_delivery(f.directory,reader,{'other':{digest(dict(result,items=[dict(score=86)]))}})
        proof['result']=dict(result,records=[dict(event_id='r1',start=0,end=2,spans=[])])
        proof['result_sha256']=digest(proof['result'])
        save(f.directory/'reads/synthetic-overview.json',proof);f.expose(f.directory,proof['result'])
        hashes.add(proof['result_sha256'])
        with self.assertRaisesRegex(ValueError,'实际模型请求正文'):
            release.verify_model_delivery(f.directory,reader,delivered)

    def test_catalog_preview_requires_actual_delivery_and_grants_no_source_reading(self):
        f=self.fixture;f.freeze();reader=f.evidence
        original_hashes={protocol.load(p)['result_sha256'] for p in (f.directory/'reads').glob('*.json')}
        before=deepcopy(reader._citation_records('r1'))
        result=dict(records=[],candidates=[dict(input_id='r1',preview='目录里的原句预览')],
                    total=1,cursor=0,next_cursor=None,limitation='导航不等于正文')
        proof=dict(input=dict(case_id=reader.manifest['case_id'],operation='task_catalog',args=dict(cursor=0)),
                   result=result,result_sha256=digest(result))
        path=f.directory/'reads/synthetic-catalog.json';save(path,proof);f.expose(f.directory,result)
        with self.assertRaisesRegex(ValueError,'实际模型请求正文'):
            release.verify_model_delivery(f.directory,reader,{digest(str(f.directory.resolve())):original_hashes})
        delivered={digest(str(f.directory.resolve())):original_hashes|{digest(result)}}
        release.verify_model_delivery(f.directory,reader,delivered)
        self.assertEqual(reader._citation_records('r1'),before)
        self.assertEqual(reader._citation_records('r1',context_id='catalog-only'),[])
        changed=deepcopy(result);changed['candidates'][0]['preview']='事后改写的预览'
        proof.update(result=changed,result_sha256=digest(changed));save(path,proof);f.expose(f.directory,changed)
        with self.assertRaisesRegex(ValueError,'实际模型请求正文'):
            release.verify_model_delivery(f.directory,reader,delivered)
        proof.update(result=result,result_sha256=digest(result));proof['input']['operation']='unregistered_catalog'
        save(path,proof)
        with self.assertRaisesRegex(ValueError,'实际模型请求正文'):
            release.verify_model_delivery(f.directory,reader,delivered)

    def test_incomplete_or_disputed_native_run_cannot_be_packaged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for state in ('technical_pending', 'needs_review'):
                save(root/'acceptance.json', dict(state=state, conflicts=[], production_import_allowed=False, production_touched=False))
                with self.assertRaisesRegex(ValueError, '完整且无未决分歧'):
                    release.build(root)

    def test_execution_budget_binds_original_file_bytes_not_canonical_json(self):
        root = self.fixture.root/'native-ledger'; root.mkdir()
        source = root/'implementation/tools/zhiyongli/rebuild'; source.mkdir(parents=True)
        contract = source/'candidate_contract.cjs'; contract.write_text('// 合成执行合同，仅验证账簿\n')
        files = {'candidate_contract.cjs':file_fingerprint(contract)['sha256']}
        save(root/'implementation-manifest.json', dict(files=files))
        save(root/'manifest.json', dict(case_id='synthetic'))
        save(root/'execution-policy.json', dict(require_model_exposure=True))
        save(root/'execution-budget.json', dict(case_id='synthetic', phase='candidate_assessment', max_requests=100))
        budget_sha = file_fingerprint(root/'execution-budget.json')['sha256']
        self.assertNotEqual(budget_sha, digest(protocol.load(root/'execution-budget.json')))
        save(root/'run-state.json', dict(runtime='pi', runtime_version='1.6.1', model='deepseek-v4.1-flash-local',
             reasoning_effort='high', request_limit=100, requests=1, state='completed', phase='candidate_assessment',
             execution_budget_sha256=budget_sha, contract_sha256=files['candidate_contract.cjs']))
        save(root/'request-1.json', dict(payload=dict(model='deepseek-v4.1-flash-local', reasoning_effort='high')))
        response = dict(role='assistant', content=[], stopReason='stop', responseId='synthetic-response')
        save(root/'response-1.json', response); save(root/'assistant-1.json', response)
        save(root/'http-1.json', dict(status=200))
        rows, _, _ = release.execution_chain(root)
        self.assertEqual(rows[-1]['cumulative_requests'], 1)
        with self.assertRaisesRegex(ValueError,'参数片段记录开关'):
            release.execution_chain(root,require_provider_tools=True)
        with self.assertRaisesRegex(ValueError,'HTTP正文记录开关'):
            release.execution_chain(root,require_http_body=True)
        native=protocol.load(root/'run-state.json')
        native.update(state='time_budget_exhausted',stop_cause='time_budget_exhausted',
            execution_deadline_policy='checkpoint_before_request',execution_timeout_ms=1000)
        boundary=dict(version='zhiyongli-request-boundary-20261207.1',policy='checkpoint_before_request',request_sent=False,
                      limit_ms=1000,elapsed_ms=1001,requests=1,cumulative_requests=1)
        save(root/'run-state.json',native);save(root/'time-boundary.json',boundary)
        rows,files,_=release.execution_chain(root)
        self.assertEqual(rows[-1]['checkpoint_boundary'],boundary)
        self.assertIn(str((root/'time-boundary.json').resolve()),files)
        save(root/'time-boundary.json',dict(boundary,request_sent=True))
        with self.assertRaisesRegex(ValueError,'未发送边界'):release.execution_chain(root)
        save(root/'time-boundary.json',boundary)
        with (root/'execution-budget.json').open('a') as stream:
            stream.write('\n')
        with self.assertRaisesRegex(ValueError, '真实预算'):
            release.execution_chain(root)


if __name__ == '__main__':
    unittest.main()
