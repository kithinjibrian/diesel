"""Declaring effects: each kind, and every declaration refused."""

import unittest
from datetime import timedelta

from diesel_temporal import Effect, effect


class Declarations(unittest.TestCase):
    def test_each_kind_declares(self):
        for kind in ("read", "set", "change", "irreversible"):
            self.assertIsInstance(effect("e", kind), Effect)

    def test_a_write_takes_an_identity_and_a_key_lifetime(self):
        e = effect("refund", "change", identity=[0], keys=timedelta(hours=24))
        self.assertEqual((e.identity, e.keys), ((0,), timedelta(hours=24)))
        self.assertEqual(effect("crm", "set", keys="forever").keys, "forever")

    def test_an_irreversible_effect_may_skip_in_doubt(self):
        self.assertEqual(effect("email", "irreversible", doubt="skip").doubt, "skip")

    def refused(self, error, *args, **kwargs):
        with self.assertRaises(error) as caught:
            effect(*args, **kwargs)
        return str(caught.exception)

    def test_a_kind_that_isnt_one_is_refused(self):
        self.assertIn("refund", self.refused(ValueError, "refund", "write"))
        self.assertIn("refund", self.refused(ValueError, "refund", None))

    def test_a_name_must_be_given(self):
        self.refused(ValueError, "", "read")

    def test_a_read_takes_no_identity(self):
        self.assertIn("lookup", self.refused(ValueError, "lookup", "read", identity=[0]))

    def test_identity_positions_are_distinct_non_negative_ints(self):
        self.refused(ValueError, "refund", "change", identity=[0, 0])
        self.refused(ValueError, "refund", "change", identity=[-1])
        self.refused(ValueError, "refund", "change", identity=["order"])

    def test_only_a_set_or_change_takes_a_key_lifetime(self):
        self.assertIn("email", self.refused(ValueError, "email", "irreversible", keys="forever"))
        self.refused(ValueError, "lookup", "read", keys=timedelta(hours=1))

    def test_a_key_lifetime_is_a_positive_duration_or_forever(self):
        self.refused(ValueError, "refund", "change", keys="always")
        self.refused(ValueError, "refund", "change", keys=timedelta(0))
        self.refused(ValueError, "refund", "change", keys=86400)

    def test_only_an_irreversible_effect_may_skip_in_doubt(self):
        self.assertIn("refund", self.refused(ValueError, "refund", "change", doubt="skip"))
        self.refused(ValueError, "email", "irreversible", doubt="maybe")


if __name__ == "__main__":
    unittest.main()
