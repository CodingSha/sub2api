"""核对应用性质的硬边界：仅材料不计正分，核对不变更P/M/J。"""
import unittest
from . import test_efficiency as fixtures
from .efficiency import dispatch as evaluate
from .efficiency_review import dispatch,packet
from .inventory import save
from .timeline import digest


class ApplicationCheckTests(unittest.TestCase):
    setUp=fixtures.EfficiencyTests.setUp
    tearDown=fixtures.EfficiencyTests.tearDown
    case=fixtures.EfficiencyTests.case
    item=fixtures.EfficiencyTests.item

    def review(self):
        evaluate(self.directory,'case',dict(case=self.case()))
        evaluate(self.directory,'item',self.item('E1',True));evaluate(self.directory,'item',self.item('E2',False))
        evaluate(self.directory,'finish',dict(summary='本次只重评E'))
        target=self.root/'check';target.mkdir()
        from .efficiency import load
        parent=load(self.directory/'report.json')
        save(target/'manifest.json',self.evidence.manifest)
        save(target/'review-input.json',dict(parent=str(self.directory),parent_sha256=digest(parent)))
        value=dispatch(target,'read',{})
        save(target/'exposures/request-1.json',dict(case_id=self.evidence.manifest['case_id'],result_sha256=[digest(value)]))
        return target,parent,value

    def result(self,value):
        case=value['cases'][0]
        decision={key:case[key] for key in ['id','capability_name','workflow_origin','trigger_mode','execution_state','definition','effect','limitations']}
        decision.update(use_role='applied',eligible_items=['E1'],reason='按原始任务作出实际响应',source_ids=list(value['sources']))
        return dict(decisions=[decision],items=[{key:item[key] for key in ['item_code','state','score','summary','band_reason','case_ids','limitations']}
                    for item in [self.item('E1',True),self.item('E2',False)]],summary='核对E实际应用，其他维度沿用')

    def test_material_cannot_remain_a_positive_skill_claim(self):
        target,_,value=self.review();args=self.result(value);args['decisions'][0]['use_role']='material_only'
        with self.assertRaisesRegex(ValueError,'仅材料'):dispatch(target,'finish',args)

    def test_check_preserves_pmj_and_keeps_original_candidate(self):
        target,parent,value=self.review();dispatch(target,'finish',self.result(value))
        from .efficiency import load
        output=load(target/'report.json')
        self.assertEqual(output['items'][:6],parent['items'][:6])
        self.assertEqual(load(self.directory/'report.json'),parent)
        self.assertEqual(output['efficiency_review']['first_candidate_sha256'],parent['sha256'])

    def test_ordinary_response_cannot_be_relabeled_as_workflow(self):
        target,_,value=self.review();args=self.result(value)
        args['decisions'][0]['eligible_items'].append('E2');args['items'][1]=dict(args['items'][0],item_code='E2')
        with self.assertRaisesRegex(ValueError,'衔接步骤'):dispatch(target,'finish',args)

    def test_wording_alignment_preserves_all_scores_and_evidence(self):
        target,_,value=self.review();dispatch(target,'finish',self.result(value))
        from .efficiency import load,proof
        from .efficiency_alignment import packet as wording_packet,finish as align
        parent=load(target/'report.json');directory=self.root/'wording';directory.mkdir()
        save(directory/'manifest.json',dict(case_id='wording-test'))
        save(directory/'alignment-input.json',[dict(id='fixture-week',report=str(target/'report.json'),sha256=digest(parent))])
        proof(directory,wording_packet(directory),'wording_alignment',{})
        save(directory/'exposures/request-1.json',dict(result_sha256=[digest(wording_packet(directory))]))
        cases={c['id']:c for item in parent['items'][6:] for c in item['efficiency_cases']}
        align(directory,dict(reports=[dict(id='fixture-week',summary='只按任务适配和实际作用解释本档质量。',
            items=[dict(item_code=i['item_code'],summary=i['summary'],band_reason='已核作用支持本档判断。',limitations=[]) for i in parent['items'][6:]],
            cases=[dict(id=c['id'],trigger=c['trigger'],capability_name=c['capability_name']) for c in cases.values()])]))
        result=load(directory/'fixture-week/report.json')
        self.assertEqual(result['calculation'],parent['calculation'])
        self.assertEqual(result['items'][:6],parent['items'][:6])
        self.assertEqual(result['citations'],parent['citations'])
        self.assertEqual(load(target/'report.json'),parent)
