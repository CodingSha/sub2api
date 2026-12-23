"""默认请求范围和同任务上下文复用；旧来源、累计用量和补读入口保持。"""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import candidate_protocol as protocol,candidate_stages,candidate_wire,candidate_agent
from .evidence import Evidence,freeze
from .stream_source import build_index
from .timeline import build,digest
from .task_index import build as build_task_index
from .inventory import save
from .quality_rule import ITEM_CODES


class ContextFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);root=Path(self.tmp.name)
        raw=root/'raw';raw.mkdir();rows=[]
        for n in range(1,getattr(self,'input_count',2)+1):
            rows.append('\t'.join([str(n),'fixture','session',str(n),'scope','fixture','fixture@example.invalid','1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode((getattr(self,'input_text','问题')+str(n)).encode()).decode(),base64.b64encode((getattr(self,'response_text','实际响应')+str(n)).encode()).decode(),
                'f','f','1','127.0.0.1','fixture','2026-11-02 08:0'+str(n)+':00+08']))
        (raw/'fixture.tsv').write_text('\n'.join(rows)+'\n')
        build_index(raw,root/'source.sqlite',root/'index.json');build(root/'source.sqlite',root/'timeline.sqlite',root/'index.json')
        self.case=root/'case';freeze(root/'timeline.sqlite',self.case,'fixture','session');protocol.initialize(self.case);build_task_index(self.case)
        self.e=Evidence(self.case);self.addCleanup(self.e.close)

    def expose(self,result):
        save(self.case/'exposures'/('program-'+digest(result)+'.json'),dict(case_id=self.e.manifest['case_id'],result_sha256=[digest(result)]))

    def test_default_context_does_not_silently_expand_same_session_and_optional_full_context_is_available(self):
        first=protocol.task_context(self.e,'r1',0)
        self.assertEqual({row['event_id']for row in first['records']},{'r1','r2'})
        self.assertEqual(first['scope'],'captured_request_only');self.assertIsNone(first['next_cursor'])
        self.assertEqual(first['same_request_responses'],['r2'])
        args=first['optional_session_context']['args']
        wide=protocol.task_context(self.e,**args)
        self.assertEqual({row['event_id']for row in wide['records']},{'r1','r2','r3','r4'})
        self.assertEqual(len(self.e.allowed),4)
        for bad in (-1,2,True):
            with self.assertRaises(ValueError):protocol.task_context(self.e,'r1',bad)
        with self.assertRaises(ValueError):protocol.task_context(self.e,'r1',0,'other')

    def test_old_frozen_context_scope_is_unchanged(self):
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261209.97';save(self.case/protocol.MARKER,marker)
        self.assertEqual({r['event_id']for r in protocol.task_context(self.e,'r1',0)['records']},{'r1','r2','r3','r4'})
        with self.assertRaisesRegex(ValueError,'旧冻结'):protocol.task_context(self.e,'r1',0,'request')

    def test_v116_session_cursor_order_is_independent_of_request_anchor(self):
        from .task_index import context
        first=protocol.task_context(self.e,'r1',0,'session')
        other=protocol.task_context(self.e,'r3',0,'session')
        self.assertEqual(first['session_navigation'],other['session_navigation'])
        self.assertEqual(first['session_navigation']['canonical_anchor'],'r1')
        self.assertTrue(first['session_navigation']['anchor_independent'])
        navigation=lambda page:[row for row in page['records'] if row.get('relation')=='same_session_navigation']
        self.assertEqual(navigation(first),navigation(other))
        # 分页顺序稳定，当前请求的首尾仍按实际锚点单独交付，不把会话视作同一任务。
        self.assertEqual(other['current_anchor'],'r3')
        self.assertEqual(other['same_request_responses'],['r4'])
        expected={row['event_id'] for row in context(self.e,'r3',0,max_pieces=None,max_bytes=20000)['records']}
        self.assertEqual({row['event_id'] for row in navigation(other)},expected)
        cursor=0;seen=[]
        while cursor is not None:
            a=context(self.e,'r1',cursor,max_pieces=1,stable_order=True)
            b=context(self.e,'r3',cursor,max_pieces=1,stable_order=True)
            self.assertEqual(a['records'],b['records']);self.assertEqual(a['next_cursor'],b['next_cursor'])
            seen.extend(row['event_id'] for row in a['records']);cursor=a['next_cursor']
        self.assertEqual(set(seen),expected)
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261210.115';save(self.case/protocol.MARKER,marker)
        legacy=protocol.task_context(self.e,'r3',0,'session')
        self.assertNotIn('session_navigation',legacy)
        self.assertEqual(legacy['records'][0]['event_id'],'r3')

    def test_session_navigation_history_is_not_current_context_read_permission(self):
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        page=candidate_agent.dispatch(self.case,'context',dict(event_id='r3',cursor=0,scope='session'))
        before=protocol.session_navigation_progress(self.case,self.e)
        self.assertEqual(before['sessions'],[])
        self.expose(page)
        history=protocol.session_navigation_progress(self.case,self.e)
        self.assertEqual(len(history['sessions']),1)
        row=history['sessions'][0]
        self.assertTrue(row['navigation_complete']);self.assertIsNone(row['resume_args'])
        self.assertEqual(row['canonical_anchor'],'r1')
        self.assertFalse(history['grants_current_context_read_permission'])
        # 进度只解释已有真实交付，不制造新的原文读取或暴露回执。
        paths=lambda:{str(p.relative_to(self.case)):p.read_bytes() for folder in ('reads','exposures') for p in (self.case/folder).glob('*.json')}
        original=paths();protocol.session_navigation_progress(self.case,self.e)
        self.assertEqual(paths(),original)
        progress=candidate_agent.dispatch(self.case,'progress',{})
        self.assertEqual(progress['source_screening']['session_navigation'],history)

    def test_session_navigation_history_does_not_skip_missing_first_page(self):
        from .task_index import context
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        page=context(self.e,'r3',2,max_pieces=1,stable_order=True)
        result=protocol.record_read(self.case,self.e,'task_context',dict(event_id='r3',cursor=2,scope='session'),page)
        self.expose(result)
        row=protocol.session_navigation_progress(self.case,self.e)['sessions'][0]
        self.assertFalse(row['navigation_complete'])
        self.assertEqual(row['resume_args'],dict(event_id='r1',cursor=0,scope='session'))

    def test_time_neighbours_do_not_share_anchor_independent_session_cursor(self):
        original=self.e._row
        with patch.object(self.e,'_row',side_effect=lambda key:dict(original(key),session_id=None)):
            first=protocol.task_context(self.e,'r1',0,'session')['session_navigation']
            other=protocol.task_context(self.e,'r3',0,'session')['session_navigation']
        self.assertFalse(first['anchor_independent']);self.assertFalse(other['anchor_independent'])
        self.assertNotEqual(first['id'],other['id']);self.assertEqual(other['canonical_anchor'],'r3')

    def test_session_resume_anchor_does_not_point_to_restricted_source(self):
        from .task_index import context
        original=self.e._row
        def restricted(key):
            row=dict(original(key))
            if key=='r1':row['metadata']=json.dumps(dict(json.loads(row['metadata']),restricted=True))
            return row
        with patch.object(self.e,'_row',side_effect=restricted):
            page=context(self.e,'r3',0,stable_order=True)
        self.assertEqual(page['session_navigation']['canonical_anchor'],'r2')
        self.assertNotIn('r1',[row['event_id'] for row in page['records']])

    def test_pending_navigation_page_can_be_redelivered_but_new_pages_cannot_skip_disposition(self):
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        page=protocol.dispatch(self.case,'batch',dict(cursor=0));self.expose(page)
        again=protocol.dispatch(self.case,'batch',dict(cursor=0))
        self.assertEqual(candidate_wire.decode(page),candidate_wire.decode(again))
        self.assertTrue(protocol.pending_groups(self.case,self.e))
        with self.assertRaisesRegex(ValueError,'尚未处置'):protocol.dispatch(self.case,'batch',dict(cursor=1))
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261209.97';save(self.case/protocol.MARKER,marker)
        with patch.object(protocol,'VERSION',marker['version']):
            with self.assertRaisesRegex(ValueError,'尚未处置'):protocol.dispatch(self.case,'batch',dict(cursor=0))

    def test_same_task_grades_claims_and_remaining_grades_keep_context_but_task_changes_do_not(self):
        marker=protocol.load(self.case/protocol.MARKER);marker['version']='zhiyongli-evidence-candidate-20261210.104';save(self.case/protocol.MARKER,marker)
        save(self.case/'candidate-selection.json',dict(tasks=[dict(task_id=t,selected=True)for t in ('t1','t2')]))
        saved=dict(analysis={},items=[]);save(self.case/'task-agent-staged.json',saved)
        self.assertEqual(candidate_stages.current(self.case),dict(name='task_assessment',task_id='t1'))
        saved['items']=[dict(item_code=c,quality_score=dict(observations=[dict(task_id='t1',facet_code=c+str(n))for n in (1,2,3)]))for c in ITEM_CODES[:6]]
        save(self.case/'task-agent-staged.json',saved)
        self.assertEqual(candidate_stages.current(self.case),dict(name='task_assessment',task_id='t1'))
        save(self.case/'candidate-task-claims.json',{'t1':dict(completion=dict(saved=True))})
        self.assertEqual(candidate_stages.current(self.case),dict(name='task_assessment',task_id='t1'))
        saved['items'] += [dict(item_code=c,quality_score=dict(observations=[dict(task_id='t1',facet_code=c+str(n))for n in (1,2,3)]))for c in ITEM_CODES[6:]]
        save(self.case/'task-agent-staged.json',saved)
        self.assertEqual(candidate_stages.current(self.case),dict(name='task_assessment',task_id='t2'))

    def test_partial_disposition_progress_returns_readable_page_not_group_offset(self):
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        page=protocol.dispatch(self.case,'batch',dict(cursor=0));self.expose(page)
        groups=candidate_wire.decode(page)['groups'];self.assertEqual(len(groups),2)
        first=groups[0];alias=first['record_ids'][0]
        protocol.dispatch(self.case,'dispositions',dict(items=[dict(group_id=first['group_id'],
            disposition='unresolved',task_id=None,reason='合成待核归属，不计分',refs=[dict(event_id=alias,observation='occurrence')])]))
        # 原错误将第2组的位置1作为新页游标，现有禁止跳页守卫会拒绝它。
        with self.assertRaisesRegex(ValueError,'尚未处置'):protocol.dispatch(self.case,'batch',dict(cursor=1))
        with patch.object(protocol,'VERSION','zhiyongli-evidence-candidate-20261210.103'):
            marker=protocol.load(self.case/protocol.MARKER);marker['version']=protocol.VERSION;save(self.case/protocol.MARKER,marker)
            cursor=protocol.navigation_resume_cursor(self.case,self.e)
            self.assertEqual(cursor,0)
            progress=candidate_agent.dispatch(self.case,'progress',{})
            self.assertEqual(progress['source_screening']['next_undisposed_cursor'],cursor)
            again=protocol.dispatch(self.case,'batch',dict(cursor=cursor))
            self.assertEqual(candidate_wire.decode(page),candidate_wire.decode(again))
            self.assertEqual(set(protocol.state(self.case)),{first['group_id']})
            # 旧合同仍返回原位置，不追认历史失败为新版本成功。
            marker['version']='zhiyongli-evidence-candidate-20261210.102';save(self.case/protocol.MARKER,marker)
            self.assertEqual(protocol.navigation_resume_cursor(self.case,self.e),1)

    def test_completed_navigation_has_no_resume_cursor(self):
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        page=protocol.dispatch(self.case,'batch',dict(cursor=0));self.expose(page)
        rows=[dict(group_id=row['group_id'],disposition='unresolved',task_id=None,reason='合成待核归属，不计分',
                   refs=[dict(event_id=row['record_ids'][0],observation='occurrence')])for row in candidate_wire.decode(page)['groups']]
        protocol.dispatch(self.case,'dispositions',dict(items=rows))
        self.assertIsNone(protocol.navigation_resume_cursor(self.case,self.e))
