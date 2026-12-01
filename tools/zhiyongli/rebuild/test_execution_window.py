import unittest
from datetime import datetime

from .execution_window import estimate, weekly_window,allowed_at,phase_capacity


class ExecutionWindowTests(unittest.TestCase):
    def test_full_history_is_marked_incremental_when_it_exceeds_weekly_window(self):
        value = estimate(candidate_inputs=21968, candidate_chars=42598155,
                         requests_per_input=8.68, seconds_per_request=5.35)
        self.assertFalse(value['fits_window'])
        self.assertEqual(value['recommendation'], 'incremental_delta')
        self.assertGreater(value['active_hours'], 100)

    def test_small_delta_can_fit_nightly_and_weekend_window(self):
        value = estimate(candidate_inputs=200, candidate_chars=400000,
                         requests_per_input=3, seconds_per_request=5)
        self.assertTrue(value['fits_window'])
        self.assertEqual(value['recommendation'], 'eligible_for_window')
        self.assertEqual(weekly_window()['deadline'], '周一09:00前')
        self.assertEqual(weekly_window()['available_hours'],98)

    def test_windows_use_shanghai_time_and_exclude_workday_daytime(self):
        self.assertFalse(allowed_at(datetime.fromisoformat('2026-11-27T22:00:00+08:00')))
        self.assertTrue(allowed_at(datetime.fromisoformat('2026-11-27T23:00:00+08:00')))
        self.assertTrue(allowed_at(datetime.fromisoformat('2026-11-28T14:00:00+08:00')))
        self.assertTrue(allowed_at(datetime.fromisoformat('2026-11-30T08:59:00+08:00')))
        self.assertFalse(allowed_at(datetime.fromisoformat('2026-11-30T09:00:00+08:00')))
        self.assertEqual(phase_capacity(99)['first_attempt_hours'],24.75)
        self.assertEqual(phase_capacity(99)['maximum_model_hours'],49.5)
        self.assertFalse(phase_capacity(198)['model_phases_fit'])


if __name__ == '__main__':
    unittest.main()
