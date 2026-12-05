import unittest

from todo_sync.merge import merge


class MergeTest(unittest.TestCase):
    def test_only_local(self):
        self.assertEqual(merge(["a"], ["a", "b"], ["a"]), ["a", "b"])

    def test_only_remote(self):
        self.assertEqual(merge(["a"], ["a"], ["a", "c"]), ["a", "c"])

    def test_both_add(self):
        self.assertEqual(merge(["a"], ["a", "b"], ["a", "c"]), ["a", "b", "c"])

    def test_remote_insert_keeps_position(self):
        self.assertEqual(merge(["a", "z"], ["a", "z", "l"], ["a", "r", "z"]), ["a", "r", "z", "l"])

    def test_remote_delete_local_add(self):
        self.assertEqual(merge(["a", "b"], ["a", "b", "c"], ["a"]), ["a", "c"])

    def test_both_delete_same(self):
        self.assertEqual(merge(["a", "b", "c"], ["a", "c", "x"], ["a", "c"]), ["a", "c", "x"])

    def test_modified_line_keeps_both(self):
        out = merge(["- [ ] a"], ["- [ ] a", "- [ ] b"], ["- [x] a"])
        self.assertEqual(out, ["- [x] a", "- [ ] b"])

    def test_conflicting_edit_never_loses(self):
        out = merge(["a"], ["a1"], ["a2"])
        self.assertIn("a1", out)
        self.assertIn("a2", out)

    def test_new_device_takes_remote(self):
        self.assertEqual(merge([], [], ["a", "b"]), ["a", "b"])

    def test_same_addition_not_duplicated(self):
        self.assertEqual(merge([], ["a"], ["a"]), ["a"])


if __name__ == "__main__":
    unittest.main()
