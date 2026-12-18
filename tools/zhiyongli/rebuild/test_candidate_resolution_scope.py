"""风险复核分歧不伪造整维第二轮意见；未变初评保留。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_resolution as resolution, candidate_review_scope
from . import test_candidate_resolution as fixtures
from .inventory import save
from .timeline import digest
from .quality_rule import ITEM_CODES


class ResolutionScopeTests(unittest.TestCase):
    def fixture(self):
        saved=dict(items=[dict(quality_score=dict(observations=[dict(task_id='t1',facet_code=code+str(n),
                    state='scored',level=3) for n in (1,2,3)])) for code in ITEM_CODES])
        observations={resolution.observation_id(o):o for i in saved['items'] for o in i['quality_score']['observations']}
        policy=candidate_review_scope.select(saved['items'])
        report=dict(review_sampling=dict(observation_policy=policy))
        findings=[dict(target_id=key,verdict='supported',independent_state='scored',
                       independent_level=2 if key.endswith(':P22') else 3) for key in policy['selected_target_ids']]
        review=dict(conflicts=['observation:P2:t1:P22'],findings=findings,review_scope=deepcopy(report['review_sampling']))
        return report,review,saved,observations

    def test_only_real_reviewed_conflict_is_adjudicated_and_all_initial_rows_stay(self):
        report,review,saved,observations=self.fixture();before=deepcopy((report,review,saved))
        chosen=resolution.target_scope(report,review,saved)
        self.assertEqual(chosen,{'observation:P2:t1:P22':observations['observation:P2:t1:P22']})
        self.assertEqual((report,review,saved),before)
        self.assertEqual(len(observations),24)

    def test_missing_or_extra_reviewed_criteria_and_hidden_disagreement_are_rejected(self):
        report,review,saved,_=self.fixture()
        missing=deepcopy(review);missing['findings']=missing['findings'][1:]
        extra=deepcopy(review);extra['findings'].append(dict(target_id='observation:P1:t1:P12',verdict='supported',
                                                          independent_state='scored',independent_level=3))
        hidden=deepcopy(review)
        next(row for row in hidden['findings'] if row['target_id'].endswith(':E12'))['independent_level']=2
        for changed in [missing,extra,hidden]:
            with self.assertRaises(ValueError):resolution.target_scope(report,changed,saved)

    def test_focused_review_requires_all_claims_but_only_adjudicates_disagreements(self):
        report,review,saved,_=self.fixture()
        saved['analysis']=dict(tasks=[dict(id='t1')])
        saved['claim_support']=dict(t1=dict(claims=dict(c1={},c2={})))
        review['claim_support']=dict(t1=dict(claims=dict(independent={})))
        supported=[dict(target_id='claim:t1:'+key,verdict='supported',comparison_status='not_applicable')
                   for key in ('c1','c2')]
        base=review['findings']
        review['findings']=base+supported
        self.assertEqual(set(resolution.target_scope(report,review,saved)),set(review['conflicts']))
        uncertain=dict(supported[1],verdict='uncertain')
        for rows in ([],supported[:1],supported+supported[:1],supported+[dict(uncertain,target_id='claim:t1:c3')],
                     [supported[0],uncertain],[supported[0],dict(supported[1],comparison_status='disagreed')]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                resolution.target_scope(report,dict(review,findings=base+rows),saved)
        review['conflicts'].append('claim:t1:c2')
        with self.assertRaises(ValueError):resolution.target_scope(report,review,saved)
        review['findings']=base+[supported[0],uncertain]
        self.assertEqual(set(resolution.target_scope(report,review,saved)),set(review['conflicts']))

    def test_legacy_full_dimension_still_requires_real_complete_second_opinions(self):
        _,review,saved,observations=self.fixture()
        legacy=dict(review,findings=[dict(target_id=key) for key in observations])
        self.assertEqual(len(resolution.target_scope({},legacy,saved)),6)
        with self.assertRaisesRegex(ValueError,'缺少相关维度意见'):
            resolution.target_scope({},review,saved)

    def test_claim_conflict_is_retained_as_non_scoring_resolution_target(self):
        task=dict(id='t1',goal='核对产物',goal_refs=[],outcome_refs=[],process=[])
        parent_claim=dict(id='c1',label='初评断言',parts=[],limitations=[])
        review_claim=dict(id='c1-review',label='复核断言',parts=[],limitations=[])
        saved=dict(analysis=dict(tasks=[task]),items=[],claim_support=dict(t1=dict(
            claims=dict(c1=parent_claim),completion=dict(coverage=[]))))
        review=dict(conflicts=['claim:t1:c1'],findings=[dict(target_id='claim:t1:c1',verdict='uncertain')],
                    claim_support=dict(t1=dict(claims=dict(**{'c1-review':review_claim}))))
        chosen=resolution.target_scope({},review,saved)
        target=chosen['claim:t1:c1']
        self.assertEqual(target['kind'],'claim')
        self.assertEqual(target['value']['claim_id'],'c1')
        self.assertIn('c1-review',target['value']['review_claims'])


class ResolutionScopeEntryTests(unittest.TestCase):
    def test_actual_prepare_and_recomputed_projection_keep_nonconflicting_rows(self):
        f=fixtures.ResolutionTests();f.setUp();self.addCleanup(f.doCleanups)
        p=resolution.protocol
        saved=p.load(f.parent/'task-agent-staged.json')
        saved['claim_support']=p.load(f.parent/'candidate-task-claims.json')
        for item in saved['items']:
            if item['item_code'][0]!='P':continue
            template=item['quality_score']['observations'][0]
            item['quality_score']['observations']=[dict(deepcopy(template),facet_code=item['item_code']+str(n),
                decision=f.f.decision(item['item_code']+str(n),f.f.reference)) for n in (1,2,3)]
        save(f.parent/'task-agent-staged.json',saved)
        policy=candidate_review_scope.select(saved['items'])
        report=p.load(f.parent/'report.json');report['review_sampling']=dict(observation_policy=policy)
        report['sha256']=digest({k:v for k,v in report.items() if k!='sha256'});save(f.parent/'report.json',report)
        findings=p.load(f.review/'candidate-review-staged.json')
        findings={key:row for key,row in findings.items() if key in policy['selected_target_ids']}
        # 本夹具只引入P22分歧，不同时保留旧E23合成分歧。
        for key,row in findings.items():
            code=key.split(':')[-1]
            row.update(decision=f.f.decision(code,f.f.reference),independent_state='scored',independent_level=3)
        key='observation:P2:t1:P22';findings[key].update(decision=f.f.decision('P22',f.f.reference,level=2),independent_level=2)
        findings['claim:t1:fixture']=dict(target_id='claim:t1:fixture',verdict='supported',comparison_status='not_applicable')
        save(f.review/'candidate-review-staged.json',findings)
        review=p.load(f.review/'submitted.json');review.update(report_sha256=report['sha256'],conflicts=[key],
            findings=list(findings.values()),review_scope=deepcopy(report['review_sampling']))
        save(f.review/'submitted.json',review)
        before=(f.parent/'task-agent-staged.json').read_bytes()
        f.case=f.f.root/'risk-resolution'
        with patch.object(resolution,'audit',return_value=dict(cumulative_requests=2)):
            f.packet=resolution.prepare(f.parent,f.review,f.case,program_fixture=True)
        self.assertEqual([t['id'] for t in f.packet['targets']],[key])
        f.expose_sources();page=resolution.dispatch(f.case,'page',dict(cursor=0));f.f.expose(f.case,page)
        f.submit([f.row(f.packet['targets'][0])]);resolution.dispatch(f.case,'finish',dict(limitations=['合成工程夹具']))
        from ..candidate_resolution_projection import project
        projection=project(f.case,program_fixture=True)
        self.assertEqual(projection['replaced_targets'],[key])
        original={resolution.observation_id(o):o for item in saved['items'] for o in item['quality_score']['observations']}
        projected={resolution.observation_id(o):o for item in projection['items'] for o in item['quality_score']['observations']}
        self.assertEqual(set(projected),set(original))
        for target,row in original.items():
            if target!=key:self.assertEqual(projected[target],row)
        self.assertEqual((f.parent/'task-agent-staged.json').read_bytes(),before)
        packet_path=f.case/resolution.PACKET;packet_before=packet_path.read_bytes()
        changed=p.load(packet_path);changed['targets']=[]
        changed['sha256']=digest({k:v for k,v in changed.items() if k!='sha256'});save(packet_path,changed)
        with self.assertRaisesRegex(ValueError,'分歧处理目标不对应'):
            resolution.inputs(f.case)
        packet_path.write_bytes(packet_before)
