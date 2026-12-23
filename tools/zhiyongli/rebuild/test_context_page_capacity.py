"""v116扩大无损导航页而不减少取证；旧PMJE默认分页保持。"""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from .task_index import context
from .timeline import digest


class ContextPageCapacityTests(unittest.TestCase):
    def test_only_v116_entry_uses_encoded_capacity(self):
        from . import candidate_protocol
        with tempfile.TemporaryDirectory(prefix='v116-context-entry-') as temporary:
            class Source:
                directory=Path(temporary)
            for version,expected in ((115,{}),(116,dict(max_pieces=None,max_bytes=20000,compact=True))):
                (Source.directory/'candidate-policy.json').write_text(json.dumps(
                    dict(version='zhiyongli-evidence-candidate-20261210.'+str(version))))
                evidence=Source()
                with patch('tools.zhiyongli.rebuild.task_index.context',return_value=dict(records=[])) as call:
                    candidate_protocol.task_context(evidence,'r1',1,scope='session')
                    call.assert_called_once_with(evidence,'r1',1,**expected)

    def test_batched_pages_keep_every_record_and_cursor(self):
        with tempfile.TemporaryDirectory(prefix='v116-context-capacity-') as temporary:
            directory=Path(temporary)
            with sqlite3.connect(directory/'task-index.sqlite') as db:
                db.execute('CREATE TABLE records(alias TEXT,at_epoch INT,request_row INT,session_id TEXT)')
                db.executemany('INSERT INTO records VALUES(?,?,?,?)',
                    [('r'+str(n),n,n//2,'fixture') for n in range(1,61)])
            class Source:
                def __init__(self):
                    self.directory=directory
                    self.reverse={n:'r'+str(n) for n in range(1,61)}
                def _row(self,alias):
                    n=int(alias[1:])
                    return dict(id=n,session_id='fixture',at_epoch=n,request_row=n//2,
                        body_sha256=digest(n),protocol_role='user',kind='text',metadata=json.dumps(dict(restricted=False)))
                def edges(self,alias,chars):
                    return dict(unread_middle=True,records=[dict(event_id=alias,protocol_role='user',kind='text',
                        side='request',requires_input_attribution=True,context_only=True,
                        spans=[dict(span_id=alias+':s1',start=0,end=80,text='合成原文边界，未知保留。'*8)])])
            evidence=Source()
            def collect(**options):
                cursor=0;seen=set();rows=[];pages=0
                while cursor is not None:
                    self.assertNotIn(cursor,seen);seen.add(cursor)
                    result=context(evidence,'r59',cursor,**options)
                    self.assertTrue(result['records'])
                    rows.extend(result['records']);pages+=1;cursor=result['next_cursor']
                return rows,pages
            original,old_pages=collect()
            batched,new_pages=collect(max_pieces=None,max_bytes=20000,compact=True)
            self.assertEqual(batched,original)
            self.assertEqual(len(batched),60)
            self.assertLess(new_pages,old_pages)
            self.assertEqual(old_pages,10)
            self.assertTrue(all(row['context_only'] and row['unread_middle'] for row in batched))


if __name__=='__main__':
    unittest.main()
