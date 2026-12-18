import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import v116_integration as integration


class ScheduledSourceMountTests(unittest.TestCase):
    def test_handoff_keeps_frozen_timeline_readonly_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            frozen = out/'frozen'
            alias = ['--mount', 'type=bind,src=/ssd/cohort,dst=/old/cohort,readonly']
            manifest = {'records': [], 'timeline': '/old/cohort/timeline.sqlite'}
            with patch.object(integration.formal, 'load', return_value=manifest) as load, \
                 patch.object(integration, 'legacy_source_mount', return_value=alias) as legacy, \
                 patch.object(integration.subprocess, 'run') as run, \
                 patch.object(integration.formal, 'build', return_value={}), \
                 patch.object(integration.formal, 'bundle', return_value={}):
                integration.scheduled_empty({'rules_version': 'reviewed:v116', 'user_email': 'shadow-v116@example.test'}, out/'queue.json', frozen, out, out/'repo', {}, 'sha256:candidate')
            load.assert_called_once_with(frozen/'manifest.json')
            legacy.assert_called_once_with(integration.DEFAULT_ROOT, frozen, manifest)
            command = run.call_args.args[0]
            index = command.index(alias[1])
            self.assertEqual(command[index-1], '--mount')
            self.assertLess(index, command.index('sha256:candidate'))
            self.assertEqual(command[command.index('--network')+1], 'none')
            self.assertNotIn('--model-config', command)

    def test_invalid_source_alias_stops_before_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with patch.object(integration.formal, 'load', return_value={}), \
                 patch.object(integration, 'legacy_source_mount', side_effect=ValueError('来源别名不符')), \
                 patch.object(integration.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, '来源别名不符'):
                    integration.scheduled_empty({'rules_version': 'reviewed:v116', 'user_email': 'shadow-v116@example.test'}, out/'queue.json', out/'frozen', out, out/'repo', {}, 'sha256:candidate')
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
