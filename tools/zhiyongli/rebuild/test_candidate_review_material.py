"""共享引文须保持原文、范围和缺失状态；缺项或循环引用不能通过。"""
from copy import deepcopy
import json
import unittest

from .candidate_review import material_view,expand_materials


class ReviewMaterialTests(unittest.TestCase):
    def targets(self):
        refs=[dict(event_id='r1',quote='同一原文及空行\n\n保持范围。'*30),
              dict(event_id='r2',span_id='L2p1'),dict(event_id='r3',observation='empty_content')]
        fact=dict(id='t:f1',refs=refs)
        material=dict(task_id='t',facet_code='E13',facts=[fact],
                      capabilities=[dict(trigger_refs=refs,steps=[dict(refs=refs)])])
        return [dict(target_id='observation:E1:t:E13',material=material),
                dict(target_id='observation:E1:t:E12',material=deepcopy(material))]

    def test_nested_field_fact_and_citation_sharing_restore_original_without_changing_input(self):
        original=self.targets();before=deepcopy(original)
        rows,shared=material_view(original);page=dict(targets=rows,material_shared=shared)
        self.assertEqual(expand_materials(page),before)
        self.assertEqual(original,before)
        self.assertIn('citation_ref',json.dumps(page))
        self.assertLess(len(json.dumps(page)),len(json.dumps(dict(targets=original,material_shared={}))))
        self.assertEqual(expand_materials(page)[0]['material']['facts'][0]['refs'][2],
                         dict(event_id='r3',observation='empty_content'))

    def test_missing_wrong_duplicate_or_cyclic_citation_reference_is_rejected(self):
        target=dict(target_id='t',material=dict(refs=[dict(citation_ref='m1')]))
        for shared in [{},dict(m1=dict(citation_ref='m1')),dict(m1=dict(text='不是原文引用')),
                       dict(m1=dict(citation_ref='m2'),m2=dict(citation_ref='m1'))]:
            with self.assertRaises(ValueError):expand_materials(dict(targets=[target],material_shared=shared))
        changed=deepcopy(target);changed['material']['refs'][0]['event_id']='r9'
        with self.assertRaises(ValueError):
            expand_materials(dict(targets=[changed],material_shared=dict(m1=dict(event_id='r1',span_id='L1'))))

    def test_different_windows_and_page_local_names_do_not_merge_citations(self):
        targets=self.targets();targets[1]['material']['facts'][0]['refs'][0]['quote']='另一个原文范围'*30
        rows,shared=material_view(targets)
        self.assertEqual(expand_materials(dict(targets=rows,material_shared=shared)),targets)
        other_rows,other_shared=material_view(self.targets())
        self.assertNotEqual(shared,other_shared)
        self.assertEqual(expand_materials(dict(targets=other_rows,material_shared=other_shared)),self.targets())
