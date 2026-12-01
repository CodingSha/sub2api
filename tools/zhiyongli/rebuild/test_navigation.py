"""相同正文仅供导航复用，每次来源与上下文仍分别保留。"""
import json
import unittest

from .navigation import group_sources


def row(request,event,body,*,user='u1',role='user',kind='text',placement='payload_tail'):
    return dict(id=event,request_row=request,user_id=user,body_sha256=body,protocol_role=role,kind=kind,
        actor_class='candidate_user' if role=='user' and kind=='text' else 'context',placement=placement,
        metadata=json.dumps(dict(representation='string_value',truncated=0,issues=[],source_problems=[])),
        revision='revision-'+str(request),side='request',session_id='s'+str(request),captured_at='capture-'+str(request))


class NavigationTests(unittest.TestCase):
    def test_repeated_text_keeps_all_occurrences_and_distinct_provenance(self):
        groups,_=group_sources([row(1,'a','same'),row(2,'b','same')],'namespace')
        self.assertEqual(len(groups),1)
        self.assertEqual([member['event_id'] for member in groups[0]['members']],['a','b'])
        self.assertNotEqual(groups[0]['members'][0]['session_id'],groups[0]['members'][1]['session_id'])

    def test_same_text_in_other_framing_user_or_history_is_not_reused(self):
        rows=[row(1,'s1','framing-a',role='system'),row(1,'a','same'),
              row(2,'s2','framing-b',role='system'),row(2,'b','same'),
              row(3,'c','same',placement='payload_history'),row(4,'d','same'),row(5,'e','same',user='u2')]
        groups,framings=group_sources(rows,'namespace')
        self.assertEqual(len(groups),5);self.assertEqual(len(framings),2)
        self.assertEqual(framings[0]['input_event_ids'],['a'])
        self.assertEqual(framings[0]['representative_event_ids'],['s1'])
        changed,_=group_sources(rows,'another-source-revision')
        self.assertTrue(set(row['group_id'] for row in groups).isdisjoint(row['group_id'] for row in changed))

    def test_drafts_are_not_candidates_but_unknown_structured_capture_remains(self):
        groups,_=group_sources([row(1,'draft','draft',kind='draft'),row(2,'unknown','raw',role='unknown',kind='opaque')],'namespace')
        self.assertEqual(len(groups),1);self.assertEqual(groups[0]['members'][0]['event_id'],'unknown')

    def test_flag_and_source_limits_are_part_of_navigation_identity(self):
        original=row(1,'a','same');truncated=row(2,'b','same')
        truncated['metadata']=json.dumps(dict(representation='string_value',truncated=1,issues=['capture_is_not_full_conversation'],source_problems=[]))
        groups,_=group_sources([original,truncated],'namespace');self.assertEqual(len(groups),2)

    def test_noncontiguous_or_cross_person_request_is_rejected(self):
        for rows in ([row(1,'a','x'),row(2,'b','y'),row(1,'c','z')],
                     [row(1,'a','x'),row(1,'b','y',user='u2')]):
            with self.assertRaises(ValueError):group_sources(rows,'namespace')

    def test_projection_navigation_keeps_opaque_sources_and_declared_framing(self):
        from . import test_projection as fixtures
        from .navigation import build
        fixtures.ProjectionTests.setUp(self)
        try:
            fixtures.ProjectionTests.make(self)
            value=build(self.delta,self.source,self.root/'navigation.json',start='2026-11-01T00:00:00+08:00',
                end='2026-11-09T00:00:00+08:00',excluded_service_key_ids=[179,230],excluded_user_ids=[])
            self.assertEqual(value['input_occurrences'],2)
            self.assertEqual(len(value['declared_framing_groups']),1)
            self.assertEqual(len(value['purpose_groups']),2)
            self.assertTrue(any(row['profile']['kind']=='opaque' for row in value['purpose_groups']))
        finally:fixtures.ProjectionTests.tearDown(self)


if __name__=='__main__':unittest.main()
