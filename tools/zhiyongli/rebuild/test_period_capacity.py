import unittest

from .period import MODEL_INPUT_BYTES_LIMIT, estimated_model_input_bytes


class PeriodCapacityTests(unittest.TestCase):
    def test_large_fact_packet_is_marked_for_sharding(self):
        small = {"period": {}, "rubric": {}, "facts": [{"records": ["x"]}], "tasks": []}
        large = {"period": {}, "rubric": {}, "facts": [{"records": ["x" * (MODEL_INPUT_BYTES_LIMIT + 1)]}], "tasks": []}
        self.assertLess(estimated_model_input_bytes(small), MODEL_INPUT_BYTES_LIMIT)
        self.assertGreater(estimated_model_input_bytes(large), MODEL_INPUT_BYTES_LIMIT)


if __name__ == "__main__":
    unittest.main()
