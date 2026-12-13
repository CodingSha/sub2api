"""导航无损还原、逐页全覆盖及原文实际交付边界；合成内容不作评分真值。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import candidate_navigation as navigation, candidate_protocol as protocol, candidate_wire
from . import test_candidate as fixtures


def page():
    value=dict(scope='text_navigation_with_selected_occurrences', source_header_defaults=dict(kind='text'),
               groups=[],records=[],next_cursor=None)
    for index in range(60):
        key=f'g{index}';alias=f'r{index}';text=' 原文🙂\n尾部空白  '
        group=dict(group_id=key,record_ids=[alias],input_occurrences=3,context_group=None,
                   context_count=0,additional_occurrences_cursor=1,canonical_request_context_records=2,
                   source_header=dict(chars=len(text)),occurrence_ref=dict(event_id=alias,observation='occurrence'))
        if index==1:group.pop('occurrence_ref')
        value['groups'].append(group)
        value['records'].append(dict(event_id=alias,start=0,end=len(text),unread_middle=False,
            spans=[dict(span_id=f'N0-{len(text)}',start=0,end=len(text),text=text)],source_group_id=key))
        value['records'].append(dict(event_id=alias,start=len(text),end=len(text)+2,unread_middle=True,
                                    spans=[],source_group_id=key))
    return value


class NavigationTests(unittest.TestCase):
    def test_roundtrip_preserves_whitespace_empty_spans_every_occurrence_and_absent_fields(self):
        original=page();before=deepcopy(original);wire=candidate_wire.encode(original)
        self.assertIn('navigation_encoding',wire)
        self.assertEqual(candidate_wire.decode(wire),original)
        self.assertEqual(original,before)
        self.assertEqual(candidate_wire.encode(wire),wire)
        self.assertLess(navigation.size(wire),navigation.size(original))

    def test_unknown_fields_or_noncanonical_span_ids_are_never_silently_dropped(self):
        for kind in ('group_metadata','record_metadata','span_id'):
            value=page()
            if kind=='group_metadata':value['groups'][0]['unregistered']='必须保留的新来源字段'
            elif kind=='record_metadata':value['records'][0]['unregistered']=False
            else:value['records'][0]['spans'][0]['span_id']='原始特殊编号'
            with self.subTest(kind=kind):
                wire=navigation.encode(value)
                self.assertEqual(wire,value)
                self.assertEqual(candidate_wire.decode(wire),value)

    def test_invalid_column_declarations_coordinates_and_duplicate_groups_are_rejected(self):
        base=candidate_wire.encode(page())
        for kind in ('missing_marker','columns','window_columns','duplicate','coordinate','text','mixed'):
            wire=deepcopy(base)
            if kind=='missing_marker':wire.pop('navigation_encoding')
            elif kind=='columns':wire['navigation_columns'].reverse()
            elif kind=='window_columns':wire['navigation_window_columns'].reverse()
            elif kind=='duplicate':wire['navigation_rows'][1][0]=wire['navigation_rows'][0][0]
            elif kind=='coordinate':wire['navigation_rows'][0][-1][0][0]=True
            elif kind=='text':wire['navigation_rows'][0][-1][0][-1]='伪造长度'
            else:wire['record_defaults']=dict(kind='text')
            with self.subTest(kind=kind),self.assertRaises(ValueError):candidate_wire.decode(wire)


class NavigationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.CandidateTests('runTest');self.fixture.setUp()

    def tearDown(self):self.fixture.tearDown()

    def test_116_derives_a_missing_nonterminal_cursor_from_the_unique_exposed_page(self):
        f=self.fixture
        groups={f'g{i}':dict(aliases=['r1'],canonical='r1',occurrence_ids=['r1'],
            context_group=None,context_count=0,canonical_request_context_ids=[]) for i in range(3)}
        with patch.object(protocol,'source_inventory',return_value=dict(groups=groups)):
            wire=protocol.dispatch(f.directory,'batch',dict(cursor=0)); raw=candidate_wire.decode(wire)
            f.reference=dict(event_id='r1',span_id=raw['records'][0]['spans'][0]['span_id'])
            raw['next_cursor']=3
            from .inventory import save
            proof=next(f.directory.glob('reads/candidate-task_context-*.json'))
            value=protocol.load(proof);value['result']=candidate_wire.encode(raw);value['result_sha256']=protocol.digest(value['result']);save(proof,value)
            f.expose(f.directory,value['result'])
            items=[]
            for key in groups:
                row=f.disposition('unresolved');row['group_id']=key;items.append(row)
            result=protocol.dispatch(f.directory,'save_batch',dict(items=items,next_cursor=None))
            self.assertIsNone(result['next_cursor'])
            self.assertEqual(set(protocol.state(f.directory)),set(groups))

    def test_115_or_older_still_rejects_a_missing_nonterminal_cursor(self):
        f=self.fixture
        from .inventory import save
        marker=protocol.load(f.directory/protocol.MARKER)
        save(f.directory/protocol.MARKER,dict(marker,version='zhiyongli-evidence-candidate-20261210.115'))
        with patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261210.115'), \
             patch.object(protocol,'source_inventory',return_value=dict(groups={'g1':dict(aliases=['r1'],canonical='r1',occurrence_ids=['r1'],context_group=None,context_count=0,canonical_request_context_ids=[])})):
            wire=protocol.dispatch(f.directory,'batch',dict(cursor=0));raw=candidate_wire.decode(wire);raw['next_cursor']=1
            proof=next(f.directory.glob('reads/candidate-task_context-*.json'));value=protocol.load(proof);value['result']=candidate_wire.encode(raw);value['result_sha256']=protocol.digest(value['result']);save(proof,value);f.expose(f.directory,value['result'])
            f.reference=dict(event_id='r1',span_id=raw['records'][0]['spans'][0]['span_id'])
            row=f.disposition('unresolved');row['group_id']='g1'
            with self.assertRaisesRegex(ValueError,'next_cursor'):
                protocol.dispatch(f.directory,'save_batch',dict(items=[row],next_cursor=None))

    def test_116_disposition_alias_accepts_cursor_and_uses_page_contract(self):
        f=self.fixture
        wire=protocol.dispatch(f.directory,'batch',dict(cursor=0));raw=candidate_wire.decode(wire)
        f.expose(f.directory,wire)
        record=next(row for row in raw['records'] if row.get('spans'))
        f.reference=dict(event_id=record['event_id'],span_id=record['spans'][0]['span_id'])
        row=dict(f.disposition('unresolved'),group_id=raw['groups'][0]['group_id'])
        result=protocol.dispatch(f.directory,'dispositions',dict(items=[row],next_cursor=raw['next_cursor']))
        self.assertEqual(result['state'],'navigation_saved')
        self.assertEqual(set(protocol.state(f.directory)),{row['group_id']})

    def test_disposition_reference_must_be_in_the_current_navigation_page(self):
        f=self.fixture
        f.group()
        wire=protocol.dispatch(f.directory,'batch',dict(cursor=0));raw=candidate_wire.decode(wire)
        raw['records']=[dict(record,spans=[]) for record in raw['records']]
        from .inventory import save
        proof=next(path for path in f.directory.glob('reads/candidate-task_context-*.json')
                   if candidate_wire.decode(protocol.load(path)['result']).get('scope')=='text_navigation_with_selected_occurrences')
        value=protocol.load(proof);value['result']=candidate_wire.encode(raw);value['result_sha256']=protocol.digest(value['result']);save(proof,value)
        f.expose(f.directory,value['result'])
        row=f.disposition('unresolved');row['group_id']=raw['groups'][0]['group_id']
        with self.assertRaisesRegex(ValueError,'当前实际交付导航页'):
            protocol.dispatch(f.directory,'dispositions',dict(items=[row]))

    def test_large_page_requires_actual_exposure_and_saves_all_groups_without_forty_item_limit(self):
        f=self.fixture
        # 多组共用同一合成原文，仅验证分页、引用和处置合同，不冒充真实分组结果。
        groups={f'g{i}':dict(aliases=['r1'],canonical='r1',occurrence_ids=['r1'],
            context_group=None,context_count=0,canonical_request_context_ids=[]) for i in range(100)}
        inventory=dict(groups=groups)
        with patch.object(protocol,'source_inventory',return_value=inventory) as index_read:
            wire=protocol.dispatch(f.directory,'batch',dict(cursor=0));raw=candidate_wire.decode(wire)
            self.assertEqual(index_read.call_count,1)
            self.assertEqual(len(raw['groups']),100)
            self.assertIn('navigation_encoding',wire)
            self.assertLess(navigation.size(wire),navigation.BODY_BYTES)
            f.reference=dict(event_id='r1',span_id=raw['records'][0]['spans'][0]['span_id'])
            items=[dict(f.disposition('unresolved'),group_id=key) for key in groups]
            args=dict(items=items,next_cursor=raw['next_cursor'])
            with self.assertRaises(ValueError):protocol.dispatch(f.directory,'save_batch',args)
            with self.assertRaisesRegex(ValueError,'数量'):
                protocol.dispatch(f.directory,'dispositions',dict(items=items))
            f.expose(f.directory,wire)
            self.assertEqual(len(protocol.pending_groups(f.directory,f.evidence)),100)
            with self.assertRaisesRegex(ValueError,'当前批次'):
                protocol.dispatch(f.directory,'batch',dict(cursor=100))
            # 完整还原的原文必须获得相同的实际暴露资格，而不是只统计组数。
            self.assertTrue(f.evidence.cite(f.reference).get('quote'))
            marker=protocol.load(f.directory/protocol.MARKER)
            from .inventory import save
            old=dict(marker,version='zhiyongli-evidence-candidate-20261210.102')
            save(f.directory/protocol.MARKER,old)
            with patch.object(protocol,'VERSION',old['version']):
                with self.assertRaisesRegex(ValueError,'数量'):
                    protocol.dispatch(f.directory,'dispositions',dict(items=items))
            save(f.directory/protocol.MARKER,marker)
            # 新版普通处置与已交付的大页一致；超出页大小和错误末项仍不写入。
            with self.assertRaisesRegex(ValueError,'数量'):
                protocol.dispatch(f.directory,'dispositions',dict(items=items+[deepcopy(items[-1])]))
            bad=deepcopy(items);bad[-1]['refs']=[dict(event_id='not-read',span_id='L1')]
            with self.assertRaises(ValueError):protocol.dispatch(f.directory,'dispositions',dict(items=bad))
            self.assertEqual(protocol.state(f.directory),{})
            result=protocol.dispatch(f.directory,'dispositions',dict(items=items))
            self.assertEqual(len(result['saved']),100)
            with self.assertRaisesRegex(ValueError,'next_cursor'):
                protocol.dispatch(f.directory,'save_batch',dict(args,next_cursor=900))
            before=index_read.call_count
            result=protocol.dispatch(f.directory,'save_batch',args)
            self.assertEqual(index_read.call_count-before,2)
            self.assertEqual(result['state'],'navigation_saved')
            self.assertEqual(len(protocol.state(f.directory)),100)
            self.assertEqual(protocol.pending_groups(f.directory,f.evidence),[])
            self.assertEqual(protocol.dispatch(f.directory,'save_batch',args),result)
