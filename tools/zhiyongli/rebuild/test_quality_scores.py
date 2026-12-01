"""验证质量刻度、去重、缺证及新权重；不要求人为分差。"""
import unittest
from fractions import Fraction
from .quality_scores import FACETS,aggregate,total,scoring_rubric,VERSION,CALIBRATED_VERSION


def rows(level=3,task='task1'):
    return [dict(task_id=task,facet_code=code,state='scored',level=level) for code in FACETS]


class QualityScoreTests(unittest.TestCase):
    def test_calibration_preserves_numeric_scale_and_legacy_rule(self):
        legacy=scoring_rubric(VERSION);new=scoring_rubric(CALIBRATED_VERSION)
        self.assertEqual(legacy['level_scores'],new['level_scores'])
        self.assertEqual(legacy['level_names'][4],'适用要求充分达成')
        self.assertEqual(new['level_names'][4],'突出改善有据')
        self.assertIn('充分完成要求属于本级',new['facets']['E11']['anchors'][3])
        new['facets']['E11']['anchors'][4]='改动副本'
        self.assertNotEqual(FACETS['E11']['anchors'][4],'改动副本')
    def test_quality_differences_produce_traceable_fractional_scores(self):
        data=rows();data[0]['level']=4
        result=aggregate(data)
        self.assertEqual(result['items'][0]['exact'],'90')
        self.assertEqual(result['items'][1]['exact'],'85')
        self.assertEqual(result['dimension']['exact'],'175/2')

    def test_same_task_check_cannot_be_counted_twice(self):
        with self.assertRaisesRegex(ValueError,'重复'):aggregate(rows()+[rows()[0]])

    def test_more_equal_tasks_do_not_increase_score(self):
        self.assertEqual(aggregate(rows())['dimension'],aggregate(rows()+rows(task='task2'))['dimension'])

    def test_unobserved_is_not_a_low_score_and_na_is_separate(self):
        data=rows();data[0].update(state='unobservable',level=None)
        result=aggregate(data)
        self.assertIsNone(result['items'][0]['score']);self.assertEqual(result['dimension']['score'],'85.0')
        data[0].update(state='not_applicable')
        self.assertEqual(aggregate(data)['items'][0]['score'],'85.0')

    def test_critical_confirmed_failure_is_not_hidden_by_average(self):
        data=rows();data[0]['level']=0
        self.assertEqual(aggregate(data)['dimension']['score'],'0.0')

    def test_exact_new_weights_equal_profiles_and_month_rating(self):
        dimensions=[dict(code=k,exact=v,score=v+'.0',scored_items=2,necessary_gap=False) for k,v in zip('PMJE',['70','70','75','80'])]
        result=total(dimensions,is_month=True)
        self.assertEqual(result['exact'],'147/2');self.assertEqual(result['score'],'73.5');self.assertEqual(result['rating'],'L3')
        self.assertEqual(result,total([dict(d) for d in dimensions],is_month=True))
        dimensions[-1].update(exact=None,score=None)
        self.assertIsNone(total(dimensions)['score'])


class QualityContractTests(unittest.TestCase):
    from .test_efficiency import EfficiencyTests as _fixtures
    setUp=_fixtures.setUp
    tearDown=_fixtures.tearDown
    case=_fixtures.case
    item=_fixtures.item

    def prepare(self,version=VERSION,gain_text=None):
        from .efficiency import dispatch,load,proof
        from .inventory import save
        from .timeline import digest
        from .quality_review import packet
        dispatch(self.directory,'case',dict(case=self.case()));dispatch(self.directory,'item',self.item('E1',True));dispatch(self.directory,'item',self.item('E2',False))
        dispatch(self.directory,'finish',dict(summary='旧E报告'))
        parent=load(self.directory/'report.json')
        parent['coverage']=dict(source_complete=True)
        for item in parent['items'][6:]:
            for case in item['efficiency_cases']:case.update(use_role='applied',application_review='实际使用模型响应任务')
        if gain_text:
            # 为主张去重测试提供一条完整的合成改善证据。
            ref=parent['items'][6]['efficiency_cases'][0]['execution_refs'][0]
            parent['citations'][ref]['context'].update(text=gain_text,start=0,end=len(gain_text),total_chars=len(gain_text),complete=True)
            parent['citations'][ref]['quote']=gain_text
            parent['citations'][ref]['proof']['body_sha256']=digest(gain_text)
        parent.pop('sha256');parent['sha256']=digest(parent);save(self.directory/'report.json',parent)
        target=self.root/'quality';target.mkdir();save(target/'manifest.json',dict(case_id='fixture-quality'))
        binding=dict(report=str(self.directory/'report.json'),sha256=digest(parent))
        if version==CALIBRATED_VERSION:
            binding.update(rubric_version=version,comparison_report=str(self.directory/'report.json'),comparison_sha256=digest(parent))
        save(target/'quality-input.json',binding)
        value=proof(target,packet(target),'quality_packet',{})
        save(target/'exposures/request-1.json',dict(case_id='fixture-quality',result_sha256=[digest(value)]))
        cases={c['id']:c for c in value['cases']};observations=[]
        for check in value['checks']:
            case=cases[check['case_ids'][0]]
            observations.append(dict(check,state='scored',level=3,reason='与当前阶段任务需要匹配，有实际响应',refs=case['execution_refs'],
                evidence_state='sufficient',evidence_note='已观察模型实际响应',limitations=[],responsibility=None))
            if version==CALIBRATED_VERSION:observations[-1]['excellence']=None
        return target,parent,dict(observations=observations)

    def test_program_computes_scores_and_preserves_pmj_and_sources(self):
        from .quality_review import finish
        from .efficiency import load
        target,parent,args=self.prepare();finish(target,args);report=load(target/'report.json')
        self.assertEqual(report['items'][:6],parent['items'][:6]);self.assertEqual(report['citations'],parent['citations'])
        self.assertEqual(report['calculation']['dimensions'][3]['score'],'85.0')
        self.assertEqual(load(self.directory/'report.json'),parent)

    def test_direct_scores_or_insufficient_evidence_cannot_be_submitted(self):
        from .quality_review import finish
        target,_,args=self.prepare()
        with self.assertRaisesRegex(ValueError,'不接收模型分数'):finish(target,dict(args,score=90))
        args['observations'][0]['evidence_state']='insufficient'
        with self.assertRaisesRegex(ValueError,'不能补等级'):finish(target,args)

    def test_highest_level_requires_an_actual_improvement_proof(self):
        from .quality_review import finish
        target,_,args=self.prepare(CALIBRATED_VERSION);args['observations'][0]['level']=4
        with self.assertRaisesRegex(ValueError,'突出改善证明'):finish(target,args)

    def test_one_gain_cannot_be_reused_for_two_highest_judgments(self):
        from .quality_review import finish,packet
        target,_,args=self.prepare(CALIBRATED_VERSION,gain_text='核验发现关键字段计算错误，修正后通过独立复算。');value=packet(target)
        ref=args['observations'][0]['refs'][0];quote=value['sources'][ref]['text']
        for row in args['observations'][:2]:
            row.update(level=4,excellence=dict(baseline='常规做法仅返回结果',baseline_refs=[ref],improvement='发现并处理了影响结果的具体问题',
                why_exceptional='相较常规返回改正关键错误',source_id=ref,quote=quote))
        with self.assertRaisesRegex(ValueError,'重复支撑多个最高等级'):finish(target,args)

    def test_calibrated_good_completion_is_not_automatically_full_marks(self):
        from .quality_review import finish
        from .efficiency import load
        target,parent,args=self.prepare(CALIBRATED_VERSION);finish(target,args);report=load(target/'report.json')
        self.assertEqual(report['calculation']['dimensions'][3]['score'],'85.0')
        self.assertEqual(report['rule']['quality_facets']['E11']['anchors'],scoring_rubric(CALIBRATED_VERSION)['facets']['E11']['anchors'])
        self.assertEqual(report['scoring_review']['comparison_kind'],'top_anchor_calibration')
        self.assertEqual(report['items'][:6],parent['items'][:6])
