"""验证新解析可追溯、旧候选可读，基础变化和未封口状态不能混入评审。"""
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import shutil
import tempfile
import unittest

from .cohort import plan
from .evidence import Evidence,freeze,freeze_records
from .projection import build as project,open_timeline,VERSION
from .routing import prepare,dispatch
from .stream_source import build_index
from .timeline import build,source_text


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)
        original=self.root/'original';original.mkdir()
        self.raw='{"model":"fixture","instructions":"对旧材料归因😀","input":"截断'
        self.draft='assistant: 执行转录\n\n---\nThe message the user is writing right now, cut at the cursor:\n草稿😀'
        rows=[]
        for index,(text,truncated,agent) in enumerate([(self.raw,'t','fixture'),(self.draft,'f',
                'deepseek-harness/0.2.2-rc.5 dsh-profile/desktop'),('请分析这段文字：'+self.draft,'f','fixture')],1):
            fields=[str(index),'request-'+str(index),'session','1','scope','fixture','fixture@example.invalid',
                '1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode(text.encode()).decode(),base64.b64encode(('回复'+str(index)).encode()).decode(),
                truncated,'f','1','127.0.0.1',agent,'2026-11-02 08:0'+str(index)+':00+08']
            rows.append('\t'.join(fields)+'\n')
        (original/'fixture.tsv').write_text(''.join(rows))
        self.source=self.root/'source.sqlite';self.base=self.root/'base.sqlite';self.delta=self.root/'delta.sqlite'
        build_index(original,self.source,self.root/'source.json');build(self.source,self.base,self.root/'base.json')
        self.base_hash=hashlib.sha256(self.base.read_bytes()).hexdigest()
        freeze(self.base,self.root/'old','fixture','session')

    def tearDown(self):self.temporary.cleanup()

    def make(self):return project(self.base,self.source,self.delta,self.root/'projection.json')

    def test_verified_sealed_copy_opens_without_creating_wal_or_shm(self):
        self.make();folder=self.root/'sealed';folder.mkdir();copied=folder/'timeline.sqlite'
        shutil.copyfile(self.delta,copied)
        before=hashlib.sha256(copied.read_bytes()).hexdigest()
        copied.chmod(0o400);folder.chmod(0o500)
        try:
            db=open_timeline(copied,sealed_copy=True)
            try:self.assertGreater(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
            finally:db.close()
            self.assertEqual(hashlib.sha256(copied.read_bytes()).hexdigest(),before)
            self.assertEqual([path.name for path in folder.iterdir()],['timeline.sqlite'])
        finally:folder.chmod(0o700)

    def test_sealed_copy_never_ignores_an_uncheckpointed_wal(self):
        self.make();Path(str(self.delta)+'-wal').write_bytes(b'uncheckpointed fixture')
        with self.assertRaisesRegex(ValueError,'未封口WAL'):
            open_timeline(self.delta,sealed_copy=True)

    def test_projection_keeps_old_records_and_reconstructs_fragment_proof(self):
        result=self.make()
        self.assertEqual(result['total_changed_requests'],2)
        second=self.make()
        self.assertEqual(second['counters']['reused_changed_requests'],2)
        self.assertEqual(hashlib.sha256(self.base.read_bytes()).hexdigest(),self.base_hash)
        freeze(self.delta,self.root/'new','fixture','session')
        old=Evidence(self.root/'old');new=Evidence(self.root/'new')
        try:
            self.assertEqual(old.read('r1')['spans'][0]['text'],self.raw)
            self.assertIs(old._header(old._row('r1'))['truncated'],True)
            self.assertEqual(new.manifest['timeline_version'],VERSION)
            self.assertEqual(new._validated_source_chars(),
                {event:new._row(event)['chars'] for event in new.allowed})
            kinds=[new._header(new._row(key)) for key in new.aliases]
            self.assertEqual(sum(row['requires_input_attribution'] for row in kinds),2)
            self.assertTrue(any(row['kind']=='draft' for row in kinds))
            self.assertIs(new._header(new._row('r1'))['truncated'],True)
            new.dispatch('read',dict(event_id='r1'),'framing.json')
            proof=new.cite(dict(event_id='r1',span_id='L1'))
            self.assertEqual(proof['quote'],'对旧材料归因😀')
            self.assertEqual(proof['source']['representation'],'json_prefix_string')
            with sqlite3.connect(self.source) as db:raw=source_text(db,proof['source']['frame_sha256'])
            fragment=proof['source']['source_fragment']
            self.assertEqual(json.loads(raw[fragment['start']:fragment['end']]),proof['quote'])
            self.assertEqual(new.cite(dict(event_id='r1',observation='truncated'))['metadata']['truncated'],True)
            old_responses={row[0] for row in old.db.execute("SELECT id FROM events WHERE side='response' AND active=1")}
            new_responses={row[0] for row in new.db.execute("SELECT id FROM events WHERE side='response' AND active=1")}
            self.assertEqual(old_responses,new_responses)
            # 未发送草稿不能登记为本人已发指令；正常引用包装文字的请求仍是候选。
            from .analysis import validate,VERSION as ANALYSIS_VERSION
            draft=next(key for key in new.aliases if new._row(key)['kind']=='draft')
            with self.assertRaisesRegex(ValueError,'不是候选请求'):
                validate(dict(version=ANALYSIS_VERSION,case_id=new.manifest['case_id'],tasks=[],judgments=[],limitations=[],
                    input_attributions=[dict(event_id=draft,kind='person_instruction',reason='错误认领',refs=[])]),new)
        finally:old.close();new.close()

    def test_selected_input_includes_declared_framing_in_routing_and_contexts(self):
        self.make();db=open_timeline(self.delta)
        try:target=db.execute("SELECT id FROM events WHERE request_row=1 AND kind='opaque'").fetchone()[0]
        finally:db.close()
        route=self.root/'route';manifest=freeze_records(self.delta,route,'fixture',[target]);value=prepare(route)
        self.assertEqual(len(manifest['records']),2)
        self.assertEqual(value['targets'][0]['input_id'],'r1')
        self.assertEqual(value['targets'][0]['framing_ids'],['r2'])
        result=dispatch(route,'read',{})
        self.assertEqual({row['event_id'] for row in result['records']},{'r1','r2'})
        dispatch(route,'finish',dict(items=[dict(input_id='r1',purpose='assessment_payload',reason='外层声明对旧材料归因',
            refs=[dict(event_id='r1',span_id='L1'),dict(event_id='r2',span_id='L1')])],limitations=['不证明发起人身份']))
        reader=Evidence(route)
        try:
            result=reader.input_contexts()
            self.assertEqual(result['total_inputs'],1)
            self.assertEqual(result['records'][0]['relation'],'declared_request_framing')
            self.assertEqual(result['records'][0]['spans'][0]['text'],'对旧材料归因😀')
        finally:reader.close()

    def test_partition_plan_reads_projection_without_dropping_requests(self):
        self.make()
        result=plan(self.delta,self.source,self.root/'cohort.json',start='2026-11-01T00:00:00+08:00',
            end='2026-11-09T00:00:00+08:00',excluded_service_key_ids=[179,230],excluded_user_ids=[],
            max_inputs=8,max_input_chars=24000,max_requests=200)
        self.assertEqual(result['partitioned_requests'],3)
        self.assertEqual(sum(row['candidate_inputs'] for row in result['partitions']),2)

    def test_routing_cannot_skip_framing_or_borrow_another_requests_quote(self):
        self.make();db=open_timeline(self.delta)
        try:
            target=db.execute("SELECT id FROM events WHERE request_row=1 AND kind='opaque'").fetchone()[0]
            other=db.execute("SELECT id FROM events WHERE request_row=3 AND actor_class='candidate_user'").fetchone()[0]
        finally:db.close()
        route=self.root/'route';freeze_records(self.delta,route,'fixture',[target,other]);prepare(route)
        reader=Evidence(route)
        try:reader.dispatch('read',dict(event_id='r1'),'input-only.json')
        finally:reader.close()
        row=dict(input_id='r1',purpose='assessment_payload',reason='外层归因要求',refs=[dict(event_id='r1',span_id='L1')])
        with self.assertRaisesRegex(ValueError,'声明背景尚未实际交付'):
            dispatch(route,'finish',dict(items=[row],limitations=[]))
        dispatch(route,'read',{})
        row['refs'].append(dict(event_id='r2',span_id='L1'))
        with self.assertRaisesRegex(ValueError,'只能引用对应输入'):
            dispatch(route,'finish',dict(items=[row],limitations=[]))

    def test_separate_declaration_blocks_inner_topic_and_parent_revision(self):
        self.make();db=open_timeline(self.delta)
        try:
            target=db.execute("SELECT id FROM events WHERE request_row=1 AND kind='opaque'").fetchone()[0]
            framing=db.execute("SELECT id FROM events WHERE request_row=1 AND protocol_role='system'").fetchone()[0]
        finally:db.close()
        parent=self.root/'declaration';freeze_records(self.delta,parent,'fixture',[framing]);prepare(parent,framing_only=True)
        read=dispatch(parent,'read',{})
        self.assertEqual({row['protocol_role'] for row in read['records']},{'system'})
        dispatch(parent,'finish',dict(items=[dict(input_id='r1',purpose='assessment_payload',reason='声明对旧材料归因',
            refs=[dict(event_id='r1',span_id='L1')])],limitations=[]))
        # 合成已知终态只用于验证本地契约，不代表真实模型质量。
        (parent/'run-state.json').write_text(json.dumps(dict(runtime='pi',model='deepseek-v4.1-flash-local',requests=1,state='completed')))
        (parent/'request-1.json').write_text(json.dumps(dict(payload=dict(model='deepseek-v4.1-flash-local'))))
        (parent/'response-1.json').write_text(json.dumps(dict(stopReason='stop')))
        child=self.root/'bound-input';freeze_records(self.delta,child,'fixture',[target]);value=prepare(child,declaration_cases=[parent])
        self.assertNotIn('business_request',value['targets'][0]['allowed_purposes'])
        dispatch(child,'read',{})
        from .navigation import build as navigate,annotate_declarations
        navigation=self.root/'navigation.json'
        navigate(self.delta,self.source,navigation,start='2026-11-01T00:00:00+08:00',end='2026-11-09T00:00:00+08:00',
            excluded_service_key_ids=[179,230],excluded_user_ids=[])
        pending=annotate_declarations(navigation,[],self.root/'pending-declarations.json')
        self.assertEqual(pending['pending_groups'],1)
        bound=annotate_declarations(navigation,[parent],self.root/'bound-declarations.json')
        self.assertEqual(bound['pending_groups'],0)
        self.assertFalse(bound['groups'][0]['inner_inputs_reviewed'])
        self.assertNotIn('business_request',bound['groups'][0]['allowed_input_purposes'])
        with self.assertRaisesRegex(ValueError,'已核外层声明用途冲突'):
            dispatch(child,'finish',dict(items=[dict(input_id='r1',purpose='business_request',reason='误把内层话题当当前请求',
                refs=[dict(event_id='r1',span_id='L1')])],limitations=[]))
        changed=json.loads((parent/'submitted.json').read_text());changed['limitations']=['父阶段已变化']
        (parent/'submitted.json').write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError,'外层声明判断发生变化'):dispatch(child,'read',{})

    def test_partial_route_checkpoint_survives_other_items_failure(self):
        self.make();db=open_timeline(self.delta)
        try:targets=[row[0] for row in db.execute("SELECT id FROM events WHERE active=1 AND (kind='opaque' OR actor_class='candidate_user') ORDER BY request_row")]
        finally:db.close()
        route=self.root/'partial-route';freeze_records(self.delta,route,'fixture',targets);prepare(route);dispatch(route,'read',{})
        first=dict(input_id='r1',purpose='assessment_payload',reason='原始结构化评审请求',refs=[dict(event_id='r1',span_id='L1')])
        dispatch(route,'save',first);original=(route/'routing-staged.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'逐一处置'):dispatch(route,'finish_saved',dict(limitations=[]))
        second=dict(input_id='r2',purpose='business_request',reason='明确请求分析所引文字',refs=[dict(event_id='r1',span_id='L1')])
        with self.assertRaisesRegex(ValueError,'只能引用对应输入'):dispatch(route,'save',second)
        self.assertEqual((route/'routing-staged.json').read_bytes(),original)
        second['refs']=[dict(event_id='r2',span_id='L1')];dispatch(route,'save',second)
        dispatch(route,'finish_saved',dict(limitations=['相同文字不表示相同行为']))
        self.assertEqual(len(json.loads((route/'submitted.json').read_text())['items']),2)

    def test_draft_cannot_be_laundered_through_a_valid_person_citation(self):
        from .analysis import validate,VERSION as ANALYSIS_VERSION
        self.make();db=open_timeline(self.delta)
        try:
            draft=db.execute("SELECT id FROM events WHERE kind='draft'").fetchone()[0]
            sent=db.execute("SELECT id FROM events WHERE request_row=3 AND actor_class='candidate_user'").fetchone()[0]
        finally:db.close()
        scope=self.root/'draft-attribution';freeze_records(self.delta,scope,'fixture',[draft,sent]);reader=Evidence(scope)
        try:
            reader.dispatch('window',{},'window.json');person=dict(event_id='r2',span_id='L1')
            value=dict(version=ANALYSIS_VERSION,case_id=reader.manifest['case_id'],
                input_attributions=[dict(event_id='r2',kind='person_instruction',reason='已提交的分析请求',refs=[person])],
                tasks=[dict(id='t1',title='分析引用文字',goal='分析',goal_state='observed',goal_refs=[person],
                    process=[dict(id='p1',subject='person_instruction',evidence_stage='current_instruction',text='本人已提交决定',
                        refs=[person,dict(event_id='r1',span_id='L1')])],outcome='没有结果记录',outcome_refs=[],limitations=[])],
                judgments=[],limitations=[])
            with self.assertRaisesRegex(ValueError,'未发送草稿不能证明'):validate(value,reader)
        finally:reader.close()

    def test_changed_base_and_unsealed_projection_are_rejected(self):
        self.make()
        with sqlite3.connect(self.delta) as db:db.execute("UPDATE settings SET value='building' WHERE key='build_state'")
        with self.assertRaisesRegex(ValueError,'尚未完整封口'):open_timeline(self.delta)
        with sqlite3.connect(self.delta) as db:db.execute("UPDATE settings SET value='ready' WHERE key='build_state'")
        with sqlite3.connect(self.base) as db:
            db.execute('PRAGMA journal_mode=DELETE');db.execute("INSERT INTO settings VALUES('changed','true')")
        with self.assertRaisesRegex(ValueError,'已变化'):open_timeline(self.delta)

    def test_nonempty_wal_is_rejected_before_using_immutable_base(self):
        with Path(str(self.base)+'-wal').open('wb') as handle:handle.write(b'pending')
        with self.assertRaisesRegex(ValueError,'未封口WAL'):self.make()


if __name__=='__main__':unittest.main()
