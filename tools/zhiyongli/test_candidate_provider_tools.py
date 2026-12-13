"""片段回执不追认畸形参数或能力评分。"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .candidate_provider_tools import VERSION,verify,verify_calls


class ProviderToolProofTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.data=self.root/'provider-tool-deltas-1.ndjson';self.meta=self.root/'provider-tool-deltas-1.json'
        self.data.write_text(json.dumps(dict(event_number=2,response_id='response1',choices=[dict(position=0,index=0,finish_reason='tool_calls')]))+'\n')
        self.receipt=dict(version=VERSION,request_number=1,file=self.data.name,sha256=hashlib.sha256(self.data.read_bytes()).hexdigest(),
            bytes=self.data.stat().st_size,records=1,provider_events_seen=2,closure='assistant_message',assistant_stop_reason='toolUse',
            captured_before_sdk_tool_assembly=True,network_bytes_captured=False)
        self.save();self.response=dict(stopReason='toolUse',content=[],responseId='response1')

    def save(self):self.meta.write_text(json.dumps(self.receipt))

    def test_received_fragment_files_are_returned_for_native_artifact_binding(self):
        self.assertEqual(verify(self.root,1,self.response),[self.data,self.meta])

    def test_missing_or_changed_data_cannot_be_hidden_by_a_receipt(self):
        self.data.write_text(self.data.read_text()+'{}\n')
        with self.assertRaisesRegex(ValueError,'摘要'):verify(self.root,1,self.response)
        self.data.unlink()
        with self.assertRaises(FileNotFoundError):verify(self.root,1,self.response)

    def test_incomplete_wrong_request_or_outside_path_is_rejected(self):
        for field,value in [('closure','interrupted'),('request_number',2),('file','../outside.ndjson'),
                            ('assistant_stop_reason','error'),('captured_before_sdk_tool_assembly',False)]:
            with self.subTest(field=field):
                before=self.receipt[field];self.receipt[field]=value;self.save()
                with self.assertRaisesRegex(ValueError,'证明不完整'):verify(self.root,1,self.response)
                self.receipt[field]=before
        self.save()

    def test_resigned_wrong_record_count_or_event_order_is_rejected(self):
        self.receipt['records']=2;self.save()
        with self.assertRaisesRegex(ValueError,'数量'):verify(self.root,1,self.response)
        self.receipt['records']=1;self.receipt['provider_events_seen']=1;self.save()
        with self.assertRaisesRegex(ValueError,'顺序'):verify(self.root,1,self.response)

    def test_tool_fragments_match_without_boolean_coercion_or_json_repair(self):
        raw='{"flag":true,"index":0.0}'
        records=[dict(response_id='response1',choices=[dict(position=0,tool_calls=[dict(index=0,id='call1',function=dict(name='save',arguments=raw))])])]
        response=dict(responseId='response1',content=[dict(type='toolCall',id='call1',name='save',arguments=dict(flag=True,index=0))])
        verify_calls(records,response)
        response['content'][0]['arguments']['flag']=1
        with self.assertRaisesRegex(ValueError,'偏离收到的JSON'):verify_calls(records,response)
        bad='{"flag":true stray}'
        records[0]['choices'][0]['tool_calls'][0]['function']['arguments']=bad
        response['content'][0].update(arguments={},argumentsError='Invalid JSON; Received arguments:\n'+bad)
        verify_calls(records,response)
        response['content'][0].pop('argumentsError')
        with self.assertRaisesRegex(ValueError,'不能追认成功'):verify_calls(records,response)
        bad='{"flag":NaN}'
        records[0]['choices'][0]['tool_calls'][0]['function']['arguments']=bad
        response['content'][0].update(arguments={},argumentsError='Invalid JSON; Received arguments:\n'+bad)
        verify_calls(records,response)


if __name__=='__main__':unittest.main()
