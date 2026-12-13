"""分歧计算投影的完整性与原件保持；合成正例不代表语义校准通过。"""
from copy import deepcopy
import unittest

from . import candidate_resolution_projection as projection
from .rebuild import test_candidate_resolution as fixtures
from .rebuild import candidate_resolution as resolution, candidate_protocol as protocol
from .rebuild.inventory import save
from .rebuild.timeline import digest


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ResolutionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        save(self.f.case/'implementation-manifest.json',dict(mode='explicit_program_fixture',files={}))

    def complete(self, *, unknown=False, unresolved=False):
        self.f.expose_sources();cursor=0
        while True:
            page=resolution.dispatch(self.f.case,'page',dict(cursor=cursor));self.f.f.expose(self.f.case,page)
            rows=[self.f.row(t) for t in page['targets']]
            for row in rows:
                if unknown and row['target_id'].endswith('E13'):
                    for condition in row['decision']['requirements']:
                        condition.update(assessment='unknown',support_refs=[],explanation='合成材料无法核实关键条件，保持缺证。')
                if unresolved:row['verdict']='unresolved'
            self.f.submit(rows)
            if page['next_cursor'] is None:break
            cursor=page['next_cursor']
        resolution.dispatch(self.f.case,'finish',dict(limitations=[]))

    def test_incomplete_and_program_fixture_cannot_gain_native_projection(self):
        with self.assertRaisesRegex(ValueError,'程序夹具'):
            projection.project(self.f.case)
        with self.assertRaisesRegex(ValueError,'未完整'):
            projection.project(self.f.case,program_fixture=True)
        self.complete(unresolved=True)
        with self.assertRaisesRegex(ValueError,'未完整|未决'):
            projection.project(self.f.case,program_fixture=True)

    def test_projection_changes_only_declared_observations_and_recomputes_exactly(self):
        self.complete();before=(self.f.parent/'task-agent-staged.json').read_bytes()
        value=projection.project(self.f.case,program_fixture=True)
        source=protocol.load(self.f.parent/'task-agent-staged.json')
        old={resolution.observation_id(o):o for item in source['items'] for o in item['quality_score']['observations']}
        for item in value['items']:
            for row in item['quality_score']['observations']:
                key=resolution.observation_id(row)
                if key not in value['replaced_targets']:self.assertEqual(row,old[key])
                elif row['state']=='scored':self.assertEqual(row['level'],2)
        self.assertEqual((self.f.parent/'task-agent-staged.json').read_bytes(),before)
        self.assertFalse(value['production_import_allowed']);self.assertFalse(value['native_execution_verified'])
        self.assertFalse(value['formal_report_verified']);self.assertFalse(value['independent_calculation_verified'])
        self.assertEqual(value['calculation'],value['assessment_support']['calculation'])

    def test_unknown_does_not_inherit_prior_score(self):
        self.complete(unknown=True);value=projection.project(self.f.case,program_fixture=True)
        row=next(o for item in value['items'] for o in item['quality_score']['observations'] if o['facet_code']=='E13')
        self.assertEqual(row['state'],'unobservable');self.assertIsNone(row['level']);self.assertIsNone(row['score'])
        self.assertEqual(row['case_ids'],[])

    def test_report_preserves_original_evidence_and_matches_new_calculation(self):
        self.complete(unknown=True);before=(self.f.parent/'report.json').read_bytes()
        value=projection.report(self.f.case,program_fixture=True)
        self.assertEqual((self.f.parent/'report.json').read_bytes(),before)
        self.assertEqual(value['tasks'],protocol.load(self.f.parent/'report.json')['tasks'])
        self.assertFalse(value['resolution_projection']['formal_report_verified'])
        self.assertFalse(value['resolution_projection']['production_import_allowed'])
        row=next(o for item in value['items'] for o in item['quality_score']['observations'] if o['facet_code']=='E13')
        self.assertIsNone(row['level']);self.assertIsNone(row['score'])
        self.assertTrue(all(ref in value['citations'] for ref in row['refs']))
        self.assertEqual(value['sha256'],digest({k:v for k,v in value.items() if k!='sha256'}))

    def test_resigned_tampering_still_fails_condition_and_normalized_observation_checks(self):
        self.complete()
        result=protocol.load(self.f.case/'submitted.json');original=deepcopy(result)
        for mode in ('level','display','checkpoint'):
            value=deepcopy(original);row=value['findings'][0]
            if mode=='level':row['independent_level']=4
            elif mode=='display':row['normalized_observation']['level']=4
            else:row['requirement_checkpoints_sha256']='0'*64
            save(self.f.case/'submitted.json',value)
            save(self.f.case/resolution.STAGED,{r['target_id']:r for r in value['findings']})
            save(self.f.case/'validation.json',dict(candidate_sha256=digest(value)))
            with self.assertRaisesRegex(ValueError,'等级|展示|检查点'):
                projection.project(self.f.case,program_fixture=True)
