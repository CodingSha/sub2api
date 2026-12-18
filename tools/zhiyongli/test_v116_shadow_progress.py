import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from .v116_shadow_progress import aggregate
from .reviewed_formal import EMPTY_FILES, implementation_files
from .release_gate_v116 import digest, file_sha256


class V116ShadowProgressTests(unittest.TestCase):
    def test_accepts_real_cohort_larger_than_minimum_and_rejects_smaller(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/'tools/zhiyongli/rebuild'
            source.mkdir(parents=True)
            for name in EMPTY_FILES:
                (source/name).write_text(name)
            runs = root/'runs'

            queue = root/'queue.json'
            queue.write_text(json.dumps({
                'version': 'v116', 'batch_id': 'b', 'runtime_source_root': str(root),
                'rows': [dict(job=str(i), records=0, source_manifest_sha256='x') for i in range(108)]
            }))
            result = aggregate(queue, runs, variant='repaired-h')
            self.assertEqual(result['rows'], 108)
            self.assertEqual(result['source_empty_total'], 108)

            queue.write_text(json.dumps({
                'version': 'v116', 'batch_id': 'b', 'runtime_source_root': str(root),
                'rows': [dict(job=str(i), records=0, source_manifest_sha256='x') for i in range(106)]
            }))
            with self.assertRaisesRegex(ValueError, '少于107人'):
                aggregate(queue, runs, variant='repaired-h')

    def test_aggregates_matching_internal_attempt_suffix_without_overwriting_old_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'tools/zhiyongli/rebuild'
            source.mkdir(parents=True)
            for name in EMPTY_FILES:
                (source / name).write_text(name)
            files = implementation_files(root)
            rows = [dict(job=str(i), records=0, source_case_id=str(i), shadow_job_id=str(i),
                         source_manifest_sha256='empty') for i in range(107)]
            row = dict(job='1', records=1, source_case_id='1', shadow_job_id='1')
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps(dict(case_id='case-1', user_id='1', period={'start':'a','end':'b'}, records=[1])))
            row['source_manifest_sha256'] = file_sha256(manifest)
            rows[1] = row
            queue = root / 'queue.json'
            queue.write_text(json.dumps(dict(version='v116', batch_id='b', runtime_source_root=str(root), rows=rows)))
            runs = root / 'runs'
            old = runs / 'job-1-v116-repaired-h'
            stage = old / 'assessment'
            stage.mkdir(parents=True)
            (stage / 'manifest.json').write_bytes(manifest.read_bytes())
            (stage / 'implementation-manifest.json').write_text(json.dumps(dict(files={})))
            (stage / 'run-state.json').write_text(json.dumps(dict(phase='candidate_assessment', state='completed', requests=1,
                                                                  resume_requests=0, cumulative_requests=1, request_limit=100)))
            current = runs / 'job-1-v116-repaired-h2'
            for index, (phase, name) in enumerate((('candidate_assessment', 'assessment'), ('candidate_independent_review', 'review'))):
                stage = current / name
                stage.mkdir(parents=True)
                (stage / 'manifest.json').write_bytes(manifest.read_bytes())
                (stage / 'implementation-manifest.json').write_text(json.dumps(dict(files=files)))
                (stage / 'request-1.json').write_text('{}')
                (stage / 'run-state.json').write_text(json.dumps(dict(phase=phase, state='completed', requests=1,
                                                                      resume_requests=index, cumulative_requests=index + 1,
                                                                      request_limit=100)))
            (current / 'shadow-job-context.json').write_text(json.dumps(dict(version='v116', batch_id='b', job='1',
                source_case_id='1', shadow_job_id='1', source_manifest_sha256=row['source_manifest_sha256'],
                runtime_source_root=str(root), production_touched=False, production_import_allowed=False)))
            (current / 'acceptance.json').write_text(json.dumps(dict(version='v116', state='sampled_separate_session_model_agreement',
                cumulative_requests=2, production_touched=False, production_import_allowed=False)))
            from .v116_shadow_progress import _run_candidates, _usage
            self.assertEqual(_run_candidates(runs, '1', 'repaired-h'), [old, current])
            self.assertEqual(_usage(current, row, files), (2, True))
            result = aggregate(queue, runs, variant='repaired-h')
            detail = next(item for item in result['details'] if item['job'] == '1')
            self.assertEqual(detail['status'], 'technical_completed_semantic_completed', detail)
            self.assertEqual(detail['acceptance'], str(current / 'acceptance.json'))
            self.assertEqual(result['technical_failed'], 0)

    def test_failed_and_damaged_adjudications_do_not_count_or_abort_cohort(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/'tools/zhiyongli/rebuild'
            source.mkdir(parents=True)
            for name in EMPTY_FILES:
                (source/name).write_text(name)
            files = implementation_files(root)
            rows = [dict(job=str(i), records=1, source_case_id=str(i), shadow_job_id=str(i)) for i in range(107)]
            identity = dict(version='v116', batch_id='b', runtime_source_root=str(root),
                            production_touched=False, production_import_allowed=False)
            runs = root/'runs'
            queue = root/'queue.json'
            for row in rows[:2]:
                target = runs/('job-'+row['job']+'-v116-repaired-h')
                for n, (name, phase) in enumerate([('assessment','candidate_assessment'),
                                                  ('review','candidate_independent_review'),
                                                  ('resolution','candidate_adjudication')]):
                    stage = target/name
                    stage.mkdir(parents=True)
                    (stage/'manifest.json').write_text(json.dumps(dict(case_id=row['job'])))
                    (stage/'implementation-manifest.json').write_text(json.dumps(dict(files=files)))
                    (stage/'request-1.json').write_text('{}')
                    state = 'failed' if n == 2 else 'completed'
                    (stage/'run-state.json').write_text(json.dumps(dict(phase=phase, state=state, requests=1,
                        resume_requests=n, cumulative_requests=n+1, request_limit=100)))
                row['source_manifest_sha256'] = file_sha256(stage/'manifest.json')
                (target/'shadow-job-context.json').write_text(json.dumps(dict(identity, **row)))
                acceptance = dict(identity, state='needs_review', cumulative_requests=2, conflicts=['x'],
                    review_sha256='review', candidate_report_sha256='parent')
                (target/'acceptance.json').write_text(json.dumps(acceptance))
                (target/'resolution-result.json').write_text(json.dumps(dict(directory=str(stage), cumulative_requests=3)))
            queue.write_text(json.dumps(dict(identity, rows=rows)))
            def summary():
                return aggregate(queue, runs, variant='repaired-h')
            self.assertEqual(summary()['technical_failed'], 2)
            (runs/'job-0-v116-repaired-h/resolution-result.json').write_text('{')
            state = json.loads((stage/'run-state.json').read_text())
            (stage/'run-state.json').write_text(json.dumps(dict(state, state='completed')))
            packet = dict(inherited_requests=2, review_sha256='review', report_sha256='parent',
                          conflicts=['x'], targets=[{'id':'x'}], sha256='packet', reservation='registered')
            with patch('tools.zhiyongli.rebuild.candidate_resolution.inputs', return_value=packet):
                for verdict, status, pending in [('determined','resolution_proposal_complete',[]),
                                                 ('unresolved','resolution_unresolved',['x'])]:
                    submission = dict(status=status, findings=[dict(target_id='x', verdict=verdict)],
                        unresolved=pending, packet_sha256='packet', review_sha256='review',
                        parent_report_sha256='parent', production_import_allowed=False)
                    (stage/'submitted.json').write_text(json.dumps(submission))
                    (stage/'validation.json').write_text(json.dumps(dict(candidate_sha256=digest(submission))))
                    result = summary()
                    self.assertEqual((result['technical_failed'],result['nonempty_completed'],result['model_requests']), (1,1,6))
                    self.assertEqual(result['details'][1]['resolution_state'],status)
                    self.assertEqual(result['needs_review'],1)  # 提案不代替双核验。
                (stage/'validation.json').write_text('{}')
                self.assertEqual(summary()['technical_failed'],2)
            (target/'resolution-result.json').unlink()
            (target/'acceptance.json').write_text(json.dumps(dict(acceptance, cumulative_requests=3)))
            self.assertEqual(summary()['details'][1]['reasons'], ['missing_resolution_receipt'])

    def test_counts_source_empty_and_semantic_needs_review_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/'tools/zhiyongli/rebuild'
            source.mkdir(parents=True)
            for name in EMPTY_FILES:
                (source/name).write_text(name)
            files = implementation_files(root)
            queue = {"version": "v116", "batch_id": "b", "runtime_source_root": str(root), "rows": []}
            runs = root / "runs"
            empty = root / "empty"
            for index in range(107):
                job = str(1000 + index)
                records = 0 if index < 41 else 1
                manifest = root/'manifest.json'
                manifest.write_text(json.dumps({'case_id':job}))
                row = dict(job=job, records=records, source_case_id=job, shadow_job_id=job,
                           source_manifest_sha256=file_sha256(manifest))
                queue["rows"].append(row)
                if records == 0:
                    target = empty / job
                    target.mkdir(parents=True)
                    (target/'assessment').mkdir()
                    (target/'assessment/manifest.json').write_bytes(manifest.read_bytes())
                    (target/'assessment/implementation-manifest.json').write_text(json.dumps(dict(mode='source_empty',files=files)))
                    (target / "acceptance.json").write_text(json.dumps({
                        "version": "v116", "state": "source_empty", "cumulative_requests": 0,
                        "production_touched": False, "production_import_allowed": False,
                    }))
                else:
                    target = runs / ("job-" + job + "-v116-repaired-c")
                    for phase, name in (("candidate_assessment", "assessment"), ("candidate_independent_review", "review")):
                        stage = target / name
                        stage.mkdir(parents=True)
                        (stage/'manifest.json').write_bytes(manifest.read_bytes())
                        (stage/'implementation-manifest.json').write_text(json.dumps(dict(files=files)))
                        before = int(name == 'review')
                        (stage/'request-1.json').write_text('{}')
                        (stage / "run-state.json").write_text(json.dumps(dict(phase=phase, state='completed',
                            requests=1, resume_requests=before, cumulative_requests=before+1, request_limit=100)))
                    (target / "shadow-job-context.json").write_text(json.dumps({
                        **row, "batch_id":"b", "version": "v116", "runtime_source_root": str(root),
                        "production_touched": False, "production_import_allowed": False,
                    }))
                    (target / "acceptance.json").write_text(json.dumps({
                        "version": "v116", "state": "needs_review" if index == 41 else "sampled_separate_session_model_agreement",
                        "cumulative_requests": 2, "production_touched": False, "production_import_allowed": False,
                    }))
            (root / "queue.json").write_text(json.dumps(queue))
            result = aggregate(root / "queue.json", runs, [empty], variant="repaired-c")
            self.assertEqual(result["source_empty_completed"], 41)
            self.assertEqual(result["nonempty_completed"], 66)
            self.assertEqual(result["needs_review"], 1)
            self.assertEqual(result["semantic_completed"], 65)
            self.assertEqual(result["technical_failed"], 0)
            (target/'review/implementation-manifest.json').write_text('{"files":{}}')
            result = aggregate(root/'queue.json', runs, [empty], variant='repaired-c')
            self.assertEqual(result['technical_failed'], 1)
            self.assertEqual(result['model_requests'], 130)
            self.assertEqual(result['other_snapshot_requests'], 2)
            extra = target/'continuation-2'/'review'
            extra.mkdir(parents=True)
            (extra/'manifest.json').write_bytes(manifest.read_bytes())
            (extra/'implementation-manifest.json').write_text('{"files":{}}')
            (extra/'request-1.json').write_text('{}')
            state = dict(phase='candidate_independent_review', requests=1, resume_requests=2,
                         cumulative_requests=3, request_limit=100)
            (extra/'run-state.json').write_text(json.dumps(state))
            result = aggregate(root/'queue.json', runs, [empty], variant='repaired-c')
            self.assertEqual(result['other_snapshot_requests'], 3)
            (extra/'run-state.json').write_text(json.dumps(dict(state, resume_requests=1, cumulative_requests=2)))
            result = aggregate(root/'queue.json', runs, [empty], variant='repaired-c')
            self.assertEqual(result['unverified_ledgers'], 1)
            self.assertEqual(result['nonempty_completed'], 65)
            target.rename(runs/('job-'+job+'-v116-repaired-b'))
            result = aggregate(root/'queue.json', runs, [empty], variant='repaired-c')
            self.assertEqual(result['unexecuted_with_prior_history'], [job])
            self.assertEqual(result['nonempty_completed'], 65)


if __name__ == "__main__":
    unittest.main()
