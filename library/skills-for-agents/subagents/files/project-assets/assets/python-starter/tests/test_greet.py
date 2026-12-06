import unittest

from greet import greeting


class GreetingTests(unittest.TestCase):
    def test_names_the_person(self):
        self.assertEqual(greeting("Ada"), "Hello, Ada!")

    def test_keeps_spaces_in_names(self):
        self.assertIn("Ada Lovelace", greeting("Ada Lovelace"))


if __name__ == "__main__":
    unittest.main()
