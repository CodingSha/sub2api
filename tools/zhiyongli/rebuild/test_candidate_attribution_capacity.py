"""累计归属按冻结来源约束，不把批次拆小当作突破旧累计100条的办法。"""
import base64,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from . import analysis,candidate_agent,candidate_protocol as protocol,candidate_wire,task_agent
from .evidence import Evidence,freeze
from .inventory import save
from .stream_source import build_index
from .task_index import build as build_task_index
from .timeline import build,digest


class AttributionCapacityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);root=Path(self.tmp.name)
        raw=root/'raw';raw.mkdir();rows=[]
        for n in range(101):
            rows.append('\t'.join([str(n+1),'fixture','session',str(n+1),'scope','fixture','fixture@example.invalid','1','fixture','1','fixture','openai','/responses','POST','fixture-model','200',
                base64.b64encode(('合成输入编号'+str(n+1)).encode()).decode(),base64.b64encode(('合成响应编号'+str(n+1)).encode()).decode(),
                'f','f','1','127.0.0.1','fixture','2026-11-02 08:00:00+08']))
        (raw/'fixture.tsv').write_text('\n'.join(rows)+'\n')
        build_index(raw,root/'source.sqlite',root/'index.json');build(root/'source.sqlite',root/'timeline.sqlite',root/'index.json')
        self.case=root/'case';freeze(root/'timeline.sqlite',self.case,'fixture','session');protocol.initialize(self.case);build_task_index(self.case)
        save(self.case/'execution-policy.json',dict(require_model_exposure=True))
        self.e=Evidence(self.case);self.addCleanup(self.e.close)
        page=protocol.dispatch(self.case,'batch',dict(cursor=0));groups=candidate_wire.decode(page)['groups'];self.assertEqual(len(groups),101)
        save(self.case/'exposures'/'program.json',dict(case_id=self.e.manifest['case_id'],result_sha256=[digest(page)]))
        self.rows=[dict(event_id=g['record_ids'][0],kind='uncertain',reason='合成输入归属待核，不作员工评分',refs=[g['occurrence_ref']])for g in groups]

    def store(self,rows):return candidate_agent.dispatch(self.case,'attributions',dict(items=rows))

    def test_101st_attribution_saves_after_100_without_changing_existing_entries(self):
        self.store(self.rows[:100]);before=protocol.load(self.case/'task-agent-staged.json')['analysis']['input_attributions']
        self.store(self.rows[100:]);value=protocol.load(self.case/'task-agent-staged.json')['analysis']
        self.assertEqual(len(value['input_attributions']),101);self.assertEqual(value['input_attributions'][:100],before)
        analysis.validate(value,self.e,partial=False)
        self.store(self.rows[:1]);self.assertEqual(len(protocol.load(self.case/'task-agent-staged.json')['analysis']['input_attributions']),101)

    def test_old_frozen_and_production_contracts_keep_their_existing_limit(self):
        self.store(self.rows[:100]);before=(self.case/'task-agent-staged.json').read_bytes()
        marker=protocol.load(self.case/protocol.MARKER);old=dict(marker,version='zhiyongli-evidence-candidate-20261210.103');save(self.case/protocol.MARKER,old)
        with patch.object(protocol,'VERSION',old['version']):
            with self.assertRaisesRegex(ValueError,'数组超出范围'):self.store(self.rows[100:])
        self.assertEqual((self.case/'task-agent-staged.json').read_bytes(),before)
        (self.case/protocol.MARKER).unlink()
        with self.assertRaisesRegex(ValueError,'数组超出范围'):
            task_agent.dispatch(self.case,'attributions',dict(items=self.rows[100:]))
        self.assertEqual((self.case/'task-agent-staged.json').read_bytes(),before)

    def test_unknown_input_wrong_reference_and_duplicate_array_cannot_expand_source_scope(self):
        self.store(self.rows[:100]);before=(self.case/'task-agent-staged.json').read_bytes()
        unknown=dict(self.rows[-1],event_id='outside-frozen-source')
        wrong=dict(self.rows[-1],refs=self.rows[0]['refs'])
        for row in [unknown,wrong]:
            with self.subTest(kind=row['event_id']),self.assertRaises(ValueError):self.store([row])
            self.assertEqual((self.case/'task-agent-staged.json').read_bytes(),before)
        value=protocol.load(self.case/'task-agent-staged.json')['analysis'];value['input_attributions'].append(dict(self.rows[0]))
        with self.assertRaises(ValueError):analysis.validate(value,self.e,partial=True)
