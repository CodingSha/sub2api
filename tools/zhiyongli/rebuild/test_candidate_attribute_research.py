"""逐属性研究的实发原文、原子保存及隔离边界；不作为模型语义验收。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from . import candidate_attribute_research as research
from .inventory import save
from .timeline import digest


class AttributeResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        body = '## 型号 Pro\n两个电池插槽。电池可同时供电。\n'
        self.packet = dict(research_only=True, production_import_allowed=False, score_changes_allowed=False,
                           batch_size=2, attributes=[dict(id='a1', purpose='claim', value='2'),
                                                     dict(id='a2', purpose='claim', value='并联'),
                                                     dict(id='a3', purpose='advice', value='建议核实')],
                           sources=[dict(event_id='r1', body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                                         spans=[dict(span_id='S1', start=0, end=len(body), text=body)])])
        self.write_packet(self.packet)

    def write_packet(self, packet):
        packet.pop('sha256', None)
        packet['sha256'] = digest(packet)
        save(self.directory/'input.json', packet)

    def material(self):
        return research.dispatch(self.directory, 'search', dict(terms=['电池'], cursor=0))

    def request(self, *results, number=1):
        save(self.directory/'run-state.json', dict(requests=number))
        save(self.directory/f'request-{number}.json', dict(payload=dict(messages=[
            dict(role='tool', content=json.dumps(result, ensure_ascii=False)) for result in results])))

    def batch(self):
        return research.dispatch(self.directory, 'next', {})

    def finding(self, key='a1', **changes):
        value = dict(attribute_id=key, verdict='supported', scope_relation='matched',
                     source_statement='来源明确写有两个电池插槽', source_refs=[dict(event_id='r1', span_id='S1')],
                     counterexample=None, reason='仅测试来源交付与保存合同，不是实际语义结论')
        value.update(changes)
        return value

    def store(self, *rows):
        return research.dispatch(self.directory, 'save', dict(findings=list(rows)))

    def test_generated_read_result_does_not_grant_actual_model_delivery(self):
        self.material()
        self.request(self.batch())
        with self.assertRaisesRegex(ValueError, '来源原文尚未进入'):
            self.store(self.finding())
        self.assertFalse((self.directory/research.STAGED).exists())

    def test_mutated_span_or_source_signature_does_not_gain_delivery(self):
        for change in ('span', 'sha'):
            material = self.material()
            if change == 'span':
                material['records'][0]['spans'][0]['text'] = '伪造来源'
            else:
                material['records'][0]['body_sha256'] = 'bad'
            self.request(self.batch(), material)
            with self.assertRaisesRegex(ValueError, '来源原文尚未进入'):
                self.store(self.finding())

    def test_batch_persists_idempotently_and_refuses_changed_judgment(self):
        self.request(self.batch(), self.material())
        row = self.finding()
        before = deepcopy(row)
        saved = self.store(row)
        self.assertEqual(row, before)
        self.assertEqual([r['id'] for r in saved['next_batch']['attributes']], ['a2', 'a3'])
        contents = (self.directory/research.STAGED).read_bytes()
        self.store(row)
        self.assertEqual((self.directory/research.STAGED).read_bytes(), contents)
        with self.assertRaisesRegex(ValueError, '不覆盖'):
            self.store(self.finding(reason='改写旧判断'))
        self.assertEqual((self.directory/research.STAGED).read_bytes(), contents)

    def test_target_itself_must_be_the_actual_frozen_material_delivered_to_model(self):
        batch = self.batch()
        batch['attributes'][0]['value'] = '999'
        self.request(batch, self.material())
        with self.assertRaisesRegex(ValueError, '待核属性尚未进入'):
            self.store(self.finding())

    def test_scope_unknown_cannot_be_overridden_and_claim_cannot_be_dropped_as_title(self):
        self.request(self.batch(), self.material())
        with self.assertRaisesRegex(ValueError, '不能覆盖范围未知'):
            self.store(self.finding(scope_relation='unresolved'))
        with self.assertRaisesRegex(ValueError, '事实命题不能'):
            self.store(self.finding(verdict='not_factual'))
        with self.assertRaisesRegex(ValueError, '全部冻结属性'):
            research.dispatch(self.directory, 'finish', dict(limitations=[]))

    def test_completed_research_preserves_unknown_and_never_grants_score_or_import(self):
        self.request(self.batch(), self.material())
        self.store(self.finding(), self.finding('a2', verdict='uncertain', scope_relation='unresolved',
                                               source_statement=None, source_refs=[], reason='尚未证明并联'))
        self.request(self.batch(), number=2)
        self.store(self.finding('a3', verdict='not_factual', source_statement=None, source_refs=[]))
        result = research.dispatch(self.directory, 'finish', dict(limitations=['仅合成程序验证']))
        self.assertEqual(result['completed'], 3)
        value = json.loads((self.directory/'submitted.json').read_text())
        self.assertEqual(value['findings']['a2']['arguments']['verdict'], 'uncertain')
        self.assertFalse(value['score_changes_allowed'])
        self.assertFalse(value['production_import_allowed'])
        self.assertFalse(value['semantic_correctness_verified'])
        for key in ['calculation', 'score', 'rating', 'quality_score']:
            self.assertNotIn(key, value)
        with self.assertRaisesRegex(ValueError, '已封存'):
            research.dispatch(self.directory, 'next', {})

    def test_new_context_does_not_inherit_read_credit_from_earlier_model_request(self):
        self.request(self.batch(), self.material())
        self.store(self.finding())
        self.request(self.batch(), number=2)
        with self.assertRaisesRegex(ValueError, '来源原文尚未进入'):
            self.store(self.finding('a2'))
        stored = json.loads((self.directory/research.STAGED).read_text())
        self.assertEqual(stored['findings']['a1']['request'], 1)

    def test_literal_search_keeps_all_occurrences_and_does_not_mutate_sources(self):
        body = '## 资料\n'+'电池😀'*12
        source = self.packet['sources'][0]
        source.update(body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                      spans=[dict(span_id='S1', start=0, end=len(body), text=body)])
        self.write_packet(self.packet)
        before = (self.directory/'input.json').read_bytes()
        first = research.dispatch(self.directory, 'search', dict(terms=['电池'], cursor=0))
        second = research.dispatch(self.directory, 'search', dict(terms=['电池'], cursor=first['next_cursor']))
        hits = first['matches']+second['matches']
        self.assertEqual(len(hits), 12)
        self.assertEqual(len({row['start'] for row in hits}), 12)
        self.assertIsNone(second['next_cursor'])
        self.assertTrue(all(body[row['start']:row['end']] == '电池' for row in hits))
        self.assertEqual((self.directory/'input.json').read_bytes(), before)
        self.assertLessEqual(len(json.dumps(first, ensure_ascii=False).encode()), 22000)

    def test_nonresearch_mode_or_changed_source_body_is_rejected(self):
        self.packet['score_changes_allowed'] = True
        self.write_packet(self.packet)
        with self.assertRaisesRegex(ValueError, '禁止评分'):
            self.batch()
        self.packet['score_changes_allowed'] = False
        self.packet['sources'][0]['spans'][0]['text'] = '被改写的来源'
        self.packet['sources'][0]['spans'][0]['end'] = len('被改写的来源')
        self.write_packet(self.packet)
        with self.assertRaisesRegex(ValueError, '原文摘要'):
            self.batch()

    def enable_full_source(self):
        self.packet['source_delivery_contract'] = research.FULL_SOURCE_CONTRACT
        self.write_packet(self.packet)

    def test_full_source_guard_rejects_first_hit_even_when_claim_reference_was_delivered(self):
        body = '另一个版本列有8W配置。'
        self.packet['sources'].append(dict(event_id='r2', body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                                          spans=[dict(span_id='S2', start=0, end=len(body), text=body)]))
        self.enable_full_source()
        batch = self.batch()
        self.assertEqual(batch['source_delivery']['required_pages'], [0])
        self.request(batch, self.material())
        with self.assertRaisesRegex(ValueError, '全部来源原文尚未进入'):
            self.store(self.finding())
        self.assertFalse((self.directory/research.STAGED).exists())
        page = research.dispatch(self.directory, 'source_page', dict(page=0))
        self.request(batch, page)
        self.store(self.finding())
        self.assertEqual(research.next_batch(self.directory, self.packet)['completed'], 1)

    def test_complete_pages_preserve_every_span_in_order_with_bounded_payload(self):
        source = self.packet['sources'][0]
        body = '配置😀\t' * 10000
        source['body_sha256'] = hashlib.sha256(body.encode()).hexdigest()
        source['spans'] = [dict(span_id='S'+str(start), start=start, end=min(start+500, len(body)),
                                text=body[start:start+500]) for start in range(0, len(body), 500)]
        self.enable_full_source()
        before = (self.directory/'input.json').read_bytes()
        pages = research.material_pages(self.packet)
        self.assertGreater(len(pages), 1)
        spans = [span for page in pages for record in page['records'] for span in record['spans']]
        self.assertEqual(spans, source['spans'])
        self.assertEqual(''.join(span['text'] for span in spans), body)
        for index, page in enumerate(pages):
            self.assertLessEqual(len(json.dumps(page, ensure_ascii=False).encode()), 22000)
            self.assertEqual(page, research.dispatch(self.directory, 'source_page', dict(page=index)))
        for invalid in [True, -1, len(pages)]:
            with self.assertRaisesRegex(ValueError, '页码无效'):
                research.dispatch(self.directory, 'source_page', dict(page=invalid))
        self.assertEqual((self.directory/'input.json').read_bytes(), before)

    def test_full_source_credit_expires_in_new_context_and_mutated_other_source_does_not_count(self):
        body = '另一来源。'
        self.packet['sources'].append(dict(event_id='r2', body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                                          spans=[dict(span_id='S2', start=0, end=len(body), text=body)]))
        self.enable_full_source()
        page = research.dispatch(self.directory, 'source_page', dict(page=0))
        self.request(self.batch(), page)
        self.store(self.finding())
        page['records'][1]['spans'][0]['text'] = '被换掉的其它来源'
        self.request(self.batch(), page, number=2)
        with self.assertRaisesRegex(ValueError, '全部来源原文尚未进入'):
            self.store(self.finding('a2'))
        self.assertEqual(research.next_batch(self.directory, self.packet)['completed'], 1)

    def test_legacy_packet_is_not_reinterpreted_as_full_source_contract(self):
        with self.assertRaisesRegex(ValueError, '旧研究输入未启用'):
            research.dispatch(self.directory, 'source_page', dict(page=0))
        self.assertNotIn('source_delivery', self.batch())
        self.packet['source_delivery_contract'] = 'unregistered'
        self.write_packet(self.packet)
        with self.assertRaisesRegex(ValueError, '未登记'):
            self.batch()

    def test_oversized_frozen_span_cannot_be_silently_cut_or_dropped(self):
        body = '不丢弃不利材料' * 10000
        self.packet['sources'][0].update(body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                                         spans=[dict(span_id='S1', start=0, end=len(body), text=body)])
        self.enable_full_source()
        before = (self.directory/'input.json').read_bytes()
        with self.assertRaisesRegex(ValueError, '单一冻结来源窗口超出'):
            research.dispatch(self.directory, 'source_page', dict(page=0))
        self.assertEqual((self.directory/'input.json').read_bytes(), before)
