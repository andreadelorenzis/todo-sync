import unittest

from todo_planner import todos

FILE = ["# Casa", "- [ ] spesa", "- [x] bollette", "", "note libere", "- [ ] palestra"]


class TodosTest(unittest.TestCase):
    def test_parse_ignores_free_lines(self):
        self.assertEqual(todos.parse(FILE), [(1, False, "spesa"), (2, True, "bollette"), (5, False, "palestra")])

    def test_add(self):
        self.assertEqual(todos.add([], "x"), ["- [ ] x"])

    def test_done_undo(self):
        out = todos.set_done(FILE, 3)
        self.assertEqual(out[5], "- [x] palestra")
        self.assertEqual(todos.set_done(out, 2, False)[2], "- [ ] bollette")

    def test_edit_keeps_state(self):
        self.assertEqual(todos.edit(FILE, 2, "luce")[2], "- [x] luce")

    def test_remove_keeps_free_lines(self):
        out = todos.remove(FILE, 1)
        self.assertEqual(out, ["# Casa", "- [x] bollette", "", "note libere", "- [ ] palestra"])

    def test_clear(self):
        self.assertNotIn("- [x] bollette", todos.clear(FILE))
        self.assertIn("note libere", todos.clear(FILE))

    def test_bad_number(self):
        with self.assertRaises(ValueError):
            todos.set_done(FILE, 9)

    def test_resolve_after_insert_on_top(self):
        view = ["- [ ] a", "- [ ] b"]
        now = ["- [ ] nuovo", "- [ ] a", "- [ ] b"]
        self.assertEqual(todos.resolve(view, now, 2), 3)

    def test_resolve_ignores_checkbox(self):
        self.assertEqual(todos.resolve(["- [ ] a"], ["- [x] a"], 1), 1)

    def test_resolve_duplicates(self):
        view = ["- [ ] x", "- [ ] x"]
        self.assertEqual(todos.resolve(view, ["- [ ] y"] + view, 2), 3)

    def test_resolve_gone(self):
        with self.assertRaises(ValueError):
            todos.resolve(["- [ ] a"], ["- [ ] b"], 1)

    def test_star_and_uppercase(self):
        self.assertEqual(todos.parse(["* [X] a"]), [(0, True, "a")])


if __name__ == "__main__":
    unittest.main()
