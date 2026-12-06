import unittest

from threads_mcp.help import capabilities


class HelpTests(unittest.TestCase):
    def test_shapes(self):
        self.assertIn("routes_by_goal", capabilities())
        self.assertIn("can", capabilities("comments"))
        self.assertNotIn("can", capabilities("limits"))
        self.assertEqual(capabilities("???")["topic"], "overview")
