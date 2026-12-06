import unittest

from calc import add, double


class CalcTests(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)

    def test_double(self):
        self.assertEqual(double(21), 42)


if __name__ == "__main__":
    unittest.main()
