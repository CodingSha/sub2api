"""子项取证范围完整、可追溯；不改变旧版已存判断或把未评范围补成缺证。"""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_item_selection as selection,candidate_protocol as protocol,candidate_stages
from .inventory import save
from .quality_rule import ITEM_CODES


class ItemSelectionTests(unittest.TestCase):
    def chosen(self):
        return dict(version='zhiyongli-evidence-candidate-20261210.108',
            tasks=[dict(task_id='t'+str(n),selected=True)for n in range(1,5)],
            counter_checks=[dict(item_code=code,task_ids=['t'+str(n//2+1)],reason='合成任务仅验证范围和保留原判断，不预设员工分数')
                            for n,code in enumerate(ITEM_CODES)])

    def test_four_tasks_cover_all_twenty_four_facets_without_forcing_ninety_six_rows(self):
        chosen=self.chosen();before=deepcopy(chosen);pairs=selection.expected(chosen)
        self.assertEqual(len(pairs),24)
        self.assertEqual({code for _,code in pairs},{code+str(n)for code in ITEM_CODES for n in (1,2,3)})
        self.assertEqual({task for task,_ in pairs},{'t1','t2','t3','t4'})
        saved=dict(items=[dict(item_code=code,quality_score=dict(observations=[dict(task_id=task,facet_code=facet,state='unobservable',level=None)
            for task,facet in pairs if facet.startswith(code)]))for code in ITEM_CODES])
        self.assertEqual(protocol.assessment_progress(chosen,saved)['remaining_decisions'],0)
        self.assertEqual(chosen,before)
        changed=deepcopy(saved);changed['items'][0]['quality_score']['observations'].pop()
        self.assertEqual(protocol.assessment_progress(chosen,changed)['remaining_decisions'],1)
        self.assertEqual(saved['items'][0]['quality_score']['observations'][0]['state'],'unobservable')
        changed=deepcopy(saved)
        changed['items'][0]['quality_score']['observations'].append(dict(task_id='t2',facet_code='P11',state='scored',level=3))
        self.assertEqual(protocol.assessment_progress(chosen,changed)['unexpected_count'],1)

    def test_missing_duplicate_unselected_or_silently_dropped_task_is_rejected(self):
        for kind in ['missing_item','duplicate_item','duplicate_task','unselected_task','missing_task','empty_reason']:
            chosen=self.chosen()
            if kind=='missing_item':chosen['counter_checks'].pop()
            elif kind=='duplicate_item':chosen['counter_checks'][-1]['item_code']='P1'
            elif kind=='duplicate_task':chosen['counter_checks'][0]['task_ids']=['t1','t1']
            elif kind=='unselected_task':chosen['counter_checks'][0]['task_ids']=['outside']
            elif kind=='missing_task':
                for row in chosen['counter_checks']:
                    if row['task_ids']==['t4']:row['task_ids']=['t3']
            else:chosen['counter_checks'][0]['reason']=' '
            with self.subTest(kind=kind),self.assertRaises(ValueError):selection.expected(chosen)

    def test_legacy_candidate_keeps_all_tasks_and_old_judgments_are_not_rewritten(self):
        chosen=self.chosen();chosen['version']='zhiyongli-evidence-candidate-20261210.107'
        for row in chosen['counter_checks']:row.pop('task_ids')
        self.assertEqual(len(selection.expected(chosen)),96)
        self.assertEqual(len(selection.expected(dict(tasks=chosen['tasks']))),96)

    def test_stage_continues_only_declared_items_and_requires_claims_only_for_selected_e1(self):
        with tempfile.TemporaryDirectory()as folder:
            case=Path(folder);chosen=self.chosen()
            save(case/protocol.MARKER,dict(version=chosen['version']))
            save(case/'candidate-selection.json',chosen)
            saved=dict(items=[]);save(case/'task-agent-staged.json',saved)
            self.assertEqual(candidate_stages.current(case),dict(name='task_grades',task_id='t1'))
            saved['items']=[dict(item_code=code,quality_score=dict(observations=[dict(task_id=task,facet_code=facet)
                for task,facet in selection.expected(chosen) if facet.startswith(code)and task!='t4']))for code in ITEM_CODES[:6]]
            save(case/'task-agent-staged.json',saved)
            self.assertEqual(candidate_stages.current(case),dict(name='task_claims',task_id='t4'))
            save(case/'candidate-task-claims.json',dict(t4=dict(completion=dict(saved=True))))
            self.assertEqual(candidate_stages.current(case),dict(name='task_grades',task_id='t4'))

    def test_program_empty_source_keeps_zero_model_calls_and_no_score(self):
        from .test_candidate import CandidateTests
        with patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261210.108'):
            fixture=CandidateTests();fixture.setUp()
            try:fixture.test_empty_source_completes_without_model_or_formal_report()
            finally:fixture.tearDown()
