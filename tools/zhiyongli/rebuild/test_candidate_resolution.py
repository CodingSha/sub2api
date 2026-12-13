"""分歧处理的预算、真实交付与原判断保持；合成夹具不代表语义真值。"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from . import candidate_resolution as resolution, candidate_protocol as protocol, candidate_decision
from . import test_candidate as fixtures
from .evidence import Evidence
from .inventory import save
from .timeline import digest


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.CandidateTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.f.freeze();self.f.report(workflow=True)
        self.parent=self.f.directory;staged=protocol.load(self.parent/'task-agent-staged.json')
        # 本组沿用程序报告夹具，显式补齐新版核查状态；不是原生模型提交或语义真值。
        from . import candidate_task_claims as claims
        task=staged['analysis']['tasks'][0]
        # 程序报告夹具在freeze后追加了合成响应，显式重建其对应范围，不改运行时保护。
        from .candidate_task_sources import build as source_scope
        chosen=protocol.load(self.parent/'candidate-selection.json')
        chosen['task_source_scopes']={'t1':source_scope(self.f.evidence,task)}
        save(self.parent/'candidate-selection.json',chosen)
        artifact=task['process'][1]['refs']
        claim=dict(id='fixture',label='合成文字存在',artifact_refs=artifact,limitations=[],
            content_kind='assertion',classification_reason='合成原句包含待核主张',parts=[dict(
            id='text',assertion='已经部署',artifact_refs=artifact,kind='artifact',
            goal_relation='necessary',goal_reason='合成夹具产物属性',goal_refs=task['goal_refs'],relation='direct',
            source_refs=artifact,scope_status='matched',scope_refs=artifact,explanation='仅验证程序状态，不作真实员工判断',
            support_check=dict(alternative_status='excluded',scenario='仅核夹具文字，外部业务结果不在此证明',refs=artifact,
                               source_property_quote='已经部署',property_relation='same_property'))])
        stored=dict(claim,input_sha256=digest(claim),judgment_context_id=digest(str(self.parent.resolve())))
        claim_rows={claim['id']:stored}
        finish=dict(task_id='t1',coverage=[dict(goal=task['goal'],goal_refs=task['goal_refs'],required_kind='artifact',
            part_refs=[dict(claim_id='fixture',part_id='text')],reason='合成夹具覆盖')],limitations=[])
        save(self.parent/claims.FILE,{'t1':dict(task_sha256=digest(task),claims=claim_rows,
            completion=dict(version=claims.VERSION,review_scope='scoring_relevant_goals',source_scope_sha256=chosen['task_source_scopes']['t1']['sha256'],claims_sha256=digest(claim_rows),summary=claims.aggregate([stored],finish['coverage']),
                coverage=finish['coverage'],limitations=[],input_sha256=digest(finish),judgment_context_id=digest(str(self.parent.resolve()))))})
        for item in staged['items']:
            for row in item['quality_score']['observations']:
                row['decision']=self.f.decision(row['facet_code'],self.f.reference,state=row['state'],level=row['level'])
        save(self.parent/'task-agent-staged.json',staged)
        report=protocol.load(self.parent/'report.json');report['version']=protocol.VERSION
        report['rule']['decision_policy']=candidate_decision.policy()
        report['rule']['sha256']=digest({k:v for k,v in report['rule'].items() if k!='sha256'})
        report['sha256']=digest({k:v for k,v in report.items() if k!='sha256'});save(self.parent/'report.json',report)
        self.review=self.f.root/'review';self.review.mkdir()
        shutil.copyfile(self.parent/'manifest.json',self.review/'manifest.json')
        save(self.review/'execution-policy.json',dict(require_model_exposure=True))
        evidence=Evidence(self.review)
        try:self.f.expose(self.review,evidence.dispatch('window',{},'fixture.json'))
        finally:evidence.close()
        findings={}
        for item in staged['items']:
            for row in item['quality_score']['observations']:
                key=resolution.observation_id(row);decision=deepcopy(row['decision'])
                if row['facet_code']=='E23':decision['requirements'][0]['assessment']='observed_partial'
                state,level=candidate_decision.derive(row['facet_code'],decision)
                findings[key]=dict(target_id=key,verdict='supported',decision=decision,reason='合成工程复核，不代表真实业务判断',
                    refs=[self.f.reference],independent_state=state,independent_level=level)
        self.conflict='observation:E2:t1:E23'
        save(self.review/'candidate-review-staged.json',findings)
        save(self.review/'submitted.json',dict(report_sha256=report['sha256'],status='needs_review',
            conflicts=[self.conflict],findings=list(findings.values())))
        save(self.review/'run-state.json',dict(state='completed',runtime='fixture',phase='candidate_independent_review',
            requests=1,resume_requests=1,cumulative_requests=2,request_limit=100,request_receipts={}))
        self.case=self.f.root/'resolution'
        with patch('tools.zhiyongli.rebuild.candidate_resolution.audit',return_value=dict(cumulative_requests=2)):
            self.packet=resolution.prepare(self.parent,self.review,self.case,program_fixture=True)

    def expose_sources(self):
        cursor=0
        while True:
            page=resolution.dispatch(self.case,'sources',dict(cursor=cursor));self.f.expose(self.case,page)
            if page['next_cursor'] is None:break
            cursor=page['next_cursor']

    def row(self,target,level=2):
        decision=deepcopy(target['proposals'][0]['decision'])
        for condition in decision['requirements']:condition['assessment']='observed_partial' if level==2 else 'met'
        return dict(target_id=target['id'],verdict='determined',decision=decision,reason='合成材料有具体部分达成，仅测试提案与原判断隔离',
            refs=[self.f.reference],evidence_state='sufficient',evidence_note='合成原文已交付，不代表真实能力',
            limitations=[],responsibility=None,excellence=None)

    def submit(self,rows):
        saved=protocol.load(self.case/resolution.STAGED) if (self.case/resolution.STAGED).exists() else {}
        for row in rows:
            if row['target_id'] in saved:continue
            for index,condition in enumerate(row['decision']['requirements']):
                resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=index,requirement=condition))
        return resolution.dispatch(self.case,'findings',dict(findings=rows))

    def test_conflict_expands_related_dimension_without_changing_parent_or_budget(self):
        self.assertEqual(len(self.packet['targets']),6)
        self.assertEqual({row['facet_code'] for row in self.packet['targets']},{'E11','E12','E13','E21','E22','E23'})
        self.assertEqual(protocol.load(self.case/'resume-parent.json')['cumulative_requests'],2)
        self.assertEqual(protocol.load(self.case/'execution-budget.json')['max_requests'],100)
        self.assertTrue((self.case/'program-only.json').exists())
        self.assertEqual(protocol.load(self.review/'submitted.json')['conflicts'],[self.conflict])

    def test_inherited_policy_passes_actual_native_exposure_preparation(self):
        policy=protocol.load(self.case/'resume-parent.json')['files']['execution-policy.json']
        from .inventory import file_fingerprint
        self.assertEqual(policy,file_fingerprint(self.case/'execution-policy.json')['sha256'])
        subprocess.run(['node','-e','require(process.argv[1]).prepare(process.argv[2])',
            str(Path(protocol.__file__).with_name('exposure.cjs')),str(self.case)],check=True,capture_output=True)
        self.assertTrue((self.case/'implementation-manifest.json').exists())

    def test_unexposed_target_and_source_cannot_support_proposal(self):
        target=self.packet['targets'][0]
        resolution.dispatch(self.case,'page',dict(cursor=0))
        with self.assertRaisesRegex(ValueError,'目标尚未实际交付'):
            resolution.dispatch(self.case,'findings',dict(findings=[self.row(target)]))
        page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        with self.assertRaisesRegex(ValueError,'交付|读取'):
            self.submit([self.row(target)])
        self.assertFalse((self.case/resolution.STAGED).exists())

    def test_resolution_can_differ_from_both_proposals_but_cannot_overwrite(self):
        self.expose_sources();page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        target=self.packet['targets'][0];row=self.row(target)
        before=(self.parent/'task-agent-staged.json').read_bytes()
        self.submit([row])
        self.assertEqual(protocol.load(self.case/resolution.STAGED)[target['id']]['independent_level'],2)
        self.submit([row])
        changed=self.row(target,3)
        with self.assertRaisesRegex(ValueError,'不能改档或覆盖'):
            self.submit([changed])
        self.assertEqual((self.parent/'task-agent-staged.json').read_bytes(),before)

    def test_complete_proposal_keeps_projection_and_production_unverified(self):
        self.expose_sources();cursor=0
        while True:
            page=resolution.dispatch(self.case,'page',dict(cursor=cursor));self.f.expose(self.case,page)
            targets={t['id']:t for t in self.packet['targets']}
            rows=[self.row(targets[t['id']]) for t in page['targets']]
            self.submit(rows)
            if page['next_cursor'] is None:break
            cursor=page['next_cursor']
        result=resolution.dispatch(self.case,'finish',dict(limitations=['程序夹具，不是生产验证']))
        self.assertEqual(result['state'],'resolution_proposal_complete')
        final=protocol.load(self.case/'submitted.json')
        self.assertFalse(final['projection_verified']);self.assertFalse(final['production_import_allowed'])
        self.assertEqual(len(final['findings']),6)

    def test_parent_change_and_unresolved_source_conflict_stop_resolution(self):
        path=self.parent/'task-agent-staged.json';old=path.read_bytes();path.write_bytes(old+b' ')
        with self.assertRaisesRegex(ValueError,'父原文、判断或回执已改变'):
            resolution.inputs(self.case)
        path.write_bytes(old)
        review=protocol.load(self.review/'submitted.json');review['conflicts']=['group:g1'];save(self.review/'submitted.json',review)
        with self.assertRaisesRegex(ValueError,'来源、事实或执行范围分歧'):
            resolution.prepare(self.parent,self.review,self.f.root/'other-resolution',program_fixture=True)

    def test_same_material_cannot_be_copied_to_a_new_session(self):
        copy=self.f.root/'copied-resolution';shutil.copytree(self.case,copy)
        (copy/'resume-parent.json').unlink()
        with self.assertRaisesRegex(ValueError,'复制为新会话'):
            resolution.inputs(copy)

    def test_non_native_fixture_cannot_enter_native_resolution(self):
        with self.assertRaisesRegex(ValueError,'固定模型|原生'):
            resolution.prepare(self.parent,self.review,self.f.root/'native-resolution')

    def test_resolution_output_cannot_enter_production_state_or_replace_source(self):
        for path in [Path('/state/new-resolution'),Path('/data/zhiyongli/state/new-resolution'),self.parent/'child']:
            with self.assertRaisesRegex(ValueError,'隔离|生产状态'):
                resolution.prepare(self.parent,self.review,path,program_fixture=True)

    def test_native_once_registration_blocks_new_case_before_sending(self):
        reservation=self.review.parent/('resolution-'+digest(str(self.review.resolve()))+'.json')
        save(reservation,dict(directory='existing',packet_sha256='existing'))
        with self.assertRaisesRegex(ValueError,'已登记一次分歧处理'):
            resolution.prepare(self.parent,self.review,self.f.root/'another-native-resolution')

    def test_short_outcome_requires_whole_artifact_even_when_only_a_quote_was_cited(self):
        evidence=Evidence(self.case)
        try:
            packet=dict(targets=[dict(task=dict(outcome_refs=[dict(event_id='r2',quote='已')]))])
            windows=resolution.artifact_windows(packet,evidence)
            self.assertEqual(windows,[dict(event_id='r2',start=0,end=evidence._row('r2')['chars'])])
            self.assertGreater(windows[0]['end'],len('已'))
        finally:evidence.close()

    def test_fixed_parent_policy_cannot_be_swapped_for_new_rules(self):
        report=protocol.load(self.parent/'report.json');report['rule']['decision_policy']['version']='unregistered'
        report['sha256']=digest({k:v for k,v in report.items() if k!='sha256'});save(self.parent/'report.json',report)
        with self.assertRaisesRegex(ValueError,'相同的判定合同'):
            resolution.prepare(self.parent,self.review,self.f.root/'different-policy',program_fixture=True)

    def test_unknown_remains_unscored_in_a_determined_proposal(self):
        self.expose_sources();page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        target=self.packet['targets'][0];row=self.row(target)
        for condition in row['decision']['requirements']:
            condition.update(assessment='unknown',support_refs=[],explanation='合成关键条件尚不能核实，不补基本档或充分档')
        self.submit([row])
        finding=protocol.load(self.case/resolution.STAGED)[target['id']]
        self.assertEqual(finding['independent_state'],'unobservable');self.assertIsNone(finding['independent_level'])

    def test_unresolved_verdict_cannot_be_closed_as_a_complete_proposal(self):
        self.expose_sources();cursor=0
        while True:
            page=resolution.dispatch(self.case,'page',dict(cursor=cursor));self.f.expose(self.case,page)
            targets={t['id']:t for t in self.packet['targets']};rows=[self.row(targets[t['id']]) for t in page['targets']]
            for row in rows:row['verdict']='requires_fact_revision'
            self.submit(rows)
            if page['next_cursor'] is None:break
            cursor=page['next_cursor']
        result=resolution.dispatch(self.case,'finish',dict(limitations=[]))
        self.assertEqual(result['state'],'resolution_unresolved')
        self.assertEqual(result['unresolved'],6)

    def test_requirement_cannot_skip_reading_or_change_after_checkpoint(self):
        target=self.packet['targets'][0];row=self.row(target)
        args=dict(target_id=target['id'],index=0,requirement=row['decision']['requirements'][0])
        with self.assertRaisesRegex(ValueError,'尚未实际交付'):
            resolution.dispatch(self.case,'requirement',args)
        page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        with self.assertRaisesRegex(ValueError,'交付|读取'):
            resolution.dispatch(self.case,'requirement',args)
        self.assertFalse((self.case/resolution.REQUIREMENTS).exists())
        self.expose_sources();resolution.dispatch(self.case,'requirement',args)
        resolution.dispatch(self.case,'requirement',args)
        changed=deepcopy(args);changed['requirement']['assessment']='met'
        with self.assertRaisesRegex(ValueError,'不能覆盖'):
            resolution.dispatch(self.case,'requirement',changed)
        page=resolution.dispatch(self.case,'page',dict(cursor=0))
        self.assertEqual(page['targets'][0]['requirement_checkpoints'][0]['requirement'],args['requirement'])

    def test_requirement_repeated_locator_fields_must_match_and_are_not_persisted(self):
        self.expose_sources();page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        target=self.packet['targets'][0];condition=deepcopy(self.row(target)['decision']['requirements'][0])
        condition.update(target_id=target['id'],index=0)
        resolution.dispatch(self.case,'requirement',dict(target_id=target['id'],index=0,requirement=condition))
        saved=protocol.load(self.case/resolution.REQUIREMENTS)[target['id']][0]['requirement']
        self.assertNotIn('target_id',saved)
        self.assertNotIn('index',saved)
        mismatch=deepcopy(self.row(self.packet['targets'][1])['decision']['requirements'][0])
        mismatch['target_id']=target['id']
        with self.assertRaisesRegex(ValueError,'requirement.target_id'):
            resolution.dispatch(self.case,'requirement',dict(target_id=self.packet['targets'][1]['id'],index=0,requirement=mismatch))

    def test_final_decision_cannot_bypass_omit_or_rewrite_saved_conditions(self):
        self.expose_sources();page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        row=self.row(self.packet['targets'][0])
        with self.assertRaisesRegex(ValueError,'逐项保存'):
            resolution.dispatch(self.case,'findings',dict(findings=[row]))
        condition=row['decision']['requirements'][0]
        resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=0,requirement=condition))
        changed=deepcopy(row);changed['decision']['requirements'][0]['assessment']='met'
        with self.assertRaisesRegex(ValueError,'逐字一致'):
            resolution.dispatch(self.case,'findings',dict(findings=[changed]))
        self.assertFalse((self.case/resolution.STAGED).exists())
        resolution.dispatch(self.case,'findings',dict(findings=[row]))
        with self.assertRaisesRegex(ValueError,'已判断'):
            resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=0,requirement=condition))

    def test_requirement_core_order_and_unknown_preserve_original_scoring_contract(self):
        self.expose_sources();page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        row=self.row(self.packet['targets'][0]);condition=deepcopy(row['decision']['requirements'][0])
        with self.assertRaisesRegex(ValueError,'连续保存'):
            resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=1,requirement=condition))
        wrong=deepcopy(condition);wrong.update(need_basis='observed_context')
        with self.assertRaisesRegex(ValueError,'第0项'):
            resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=0,requirement=wrong))
        unknown=deepcopy(condition);unknown.update(condition='@core',assessment='unknown',support_refs=[],explanation='当前来源不能确认，不补分。')
        resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=0,requirement=unknown))
        row['decision']['requirements']=[unknown]
        resolution.dispatch(self.case,'findings',dict(findings=[row]))
        saved=protocol.load(self.case/resolution.STAGED)[row['target_id']]
        self.assertEqual((saved['independent_state'],saved['independent_level']),('unobservable',None))

    def test_context_recovery_keeps_condition_but_cannot_borrow_old_reading_for_new_final(self):
        self.expose_sources();page=resolution.dispatch(self.case,'page',dict(cursor=0));self.f.expose(self.case,page)
        row=self.row(self.packet['targets'][0])
        resolution.dispatch(self.case,'requirement',dict(target_id=row['target_id'],index=0,requirement=row['decision']['requirements'][0]))
        save(self.case/'run-state.json',dict(requests=1,resume_requests=2,request_limit=100,state='context_budget_exhausted'))
        restored=self.f.root/'restored'
        from .production_runner import recover
        note=recover(self.case,restored,1)
        self.assertEqual(note['cumulative_requests'],3)
        self.assertEqual((restored/resolution.REQUIREMENTS).read_bytes(),(self.case/resolution.REQUIREMENTS).read_bytes())
        page=resolution.dispatch(restored,'page',dict(cursor=0));self.f.expose(restored,page)
        self.assertEqual(len(page['targets'][0]['requirement_checkpoints']),1)
        with self.assertRaisesRegex(ValueError,'交付|读取'):
            resolution.dispatch(restored,'findings',dict(findings=[row]))
        self.assertFalse((restored/resolution.STAGED).exists())
