import unittest

from .pmj_scores import FACETS, aggregate, total


def rows(level=3):
    return [
        dict(task_id='t1', facet_code=facet, state='scored', level=level)
        for facet in FACETS
    ]


class PMJScoreTests(unittest.TestCase):
    def test_normal_completion_is_level_three_score(self):
        result = aggregate(rows())
        self.assertEqual([item['score'] for item in result['items']], ['85.0', '85.0', '85.0'])

    def test_missing_item_is_not_zero_and_only_empty_dimension_blocks_total(self):
        observations = rows()
        observations[1].update(state='unobservable', level=None)
        result = aggregate(observations)
        self.assertEqual(result['items'][0]['score'], '85.0')
        self.assertEqual(result['items'][0]['scored_items'], 1)
        observations[0].update(state='unobservable', level=None)
        self.assertIsNone(aggregate(observations)['items'][0]['score'])

    def test_equally_good_extra_tasks_do_not_increase_score(self):
        original = rows()
        extra = [dict(row, task_id='t2') for row in original]
        self.assertEqual([item['exact'] for item in aggregate(original)['items']],
                         [item['exact'] for item in aggregate(original + extra)['items']])

    def test_unknown_or_boolean_levels_are_rejected(self):
        for invalid in (True, 5, -1):
            observations = rows()
            observations[0]['level'] = invalid
            with self.assertRaises(ValueError):
                aggregate(observations)

    def test_total_requires_all_dimensions_and_preserves_zero(self):
        dimensions = [dict(code=code, exact='85') for code in 'PMJE']
        dimensions[0]['exact'] = None
        self.assertIsNone(total(dimensions)['score'])
        dimensions[0]['exact'] = '0'
        self.assertEqual(total(dimensions)['score'], '63.8')
        dimensions[0]['exact'] = '101'
        with self.assertRaises(ValueError):
            total(dimensions)

    def test_exceptional_observation_only_changes_its_facet(self):
        observations = rows()
        observations[0]['level'] = 4
        result = aggregate(observations)
        self.assertEqual(result['items'][0]['score'], '92.5')
        self.assertEqual(result['items'][1]['score'], '85.0')

    def test_duplicate_task_facet_is_rejected(self):
        observations = rows() + [dict(task_id='t1', facet_code='P1', state='scored', level=3)]
        with self.assertRaises(ValueError):
            aggregate(observations)

    def test_total_keeps_25_30_20_25_weights(self):
        dimensions = [
            dict(code='P', exact='100'), dict(code='M', exact='80'),
            dict(code='J', exact='70'), dict(code='E', exact='85'),
        ]
        self.assertEqual(total(dimensions)['score'], '84.3')


if __name__ == '__main__':
    unittest.main()
