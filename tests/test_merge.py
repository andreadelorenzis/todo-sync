import unittest

from todo_planner.merge import combine_meta, merge, stamp


def m(**lines):
    """Timestamp di comodo: m(pane=5) -> la riga 'pane' è stata scritta al secondo 5."""
    return {"lines": dict(lines), "deleted": {}}


class MergeBasicTest(unittest.TestCase):
    def test_only_local(self):
        self.assertEqual(merge(["a"], ["a", "b"], ["a"]), ["a", "b"])

    def test_only_remote(self):
        self.assertEqual(merge(["a"], ["a"], ["a", "c"]), ["a", "c"])

    def test_new_device_takes_remote(self):
        self.assertEqual(merge([], [], ["a", "b"]), ["a", "b"])

    def test_same_change_on_both(self):
        self.assertEqual(merge(["a"], ["a", "x"], ["a", "x"]), ["a", "x"])

    def test_remote_delete_local_add_elsewhere(self):
        self.assertEqual(merge(["a", "b", "c"], ["a", "b", "c", "d"], ["a", "c"]), ["a", "c", "d"])

    def test_both_delete_same(self):
        self.assertEqual(merge(["a", "b", "c"], ["a", "c", "x"], ["a", "c"]), ["a", "c", "x"])


class MergePositionTest(unittest.TestCase):
    """L'esempio discusso: una riga si sposta perché sopra ne viene aggiunta una."""

    def test_insert_above_and_edit_from_either_side(self):
        base = ["pane", "succo"]
        pc = ["latte", "pane", "succo"]
        phone = ["pane integrale", "succo"]
        expected = ["latte", "pane integrale", "succo"]
        self.assertEqual(merge(base, pc, phone), expected)
        self.assertEqual(merge(base, phone, pc), expected)

    def test_remote_insert_in_the_middle(self):
        self.assertEqual(merge(["a", "z"], ["a", "z", "l"], ["a", "r", "z"]), ["a", "r", "z", "l"])


class MergeConflictTest(unittest.TestCase):
    def test_same_line_edited_newest_wins(self):
        base = ["pane", "succo"]
        pc, phone = ["pane e burro", "succo"], ["pane integrale", "succo"]
        mpc, mphone = m(**{"pane e burro": 100}), m(**{"pane integrale": 200})
        self.assertEqual(merge(base, pc, phone, mpc, mphone), ["pane integrale", "succo"])
        self.assertEqual(merge(base, phone, pc, mphone, mpc), ["pane integrale", "succo"])
        # se invece è più recente il PC, vince il PC
        mpc2 = m(**{"pane e burro": 300})
        self.assertEqual(merge(base, pc, phone, mpc2, mphone), ["pane e burro", "succo"])

    def test_done_on_one_side_edit_on_other_newest_wins(self):
        base = ["- [ ] pane"]
        a, b = ["- [x] pane"], ["- [ ] pane e latte"]
        out = merge(base, a, b, m(**{"- [x] pane": 1}), m(**{"- [ ] pane e latte": 2}))
        self.assertEqual(out, ["- [ ] pane e latte"])

    def test_rule1_both_append_keeps_both_in_time_order(self):
        base = ["a"]
        pc, phone = ["a", "latte"], ["a", "uova"]
        mpc, mphone = m(latte=200), m(uova=100)
        self.assertEqual(merge(base, pc, phone, mpc, mphone), ["a", "uova", "latte"])
        self.assertEqual(merge(base, phone, pc, mphone, mpc), ["a", "uova", "latte"])

    def test_rule1_without_timestamps_keeps_both(self):
        self.assertEqual(sorted(merge(["a"], ["a", "b"], ["a", "c"])), ["a", "b", "c"])

    def test_rule2_adjacent_edits_both_kept(self):
        base = ["pane", "succo"]
        pc, phone = ["pane integrale", "succo"], ["pane", "succo d'arancia"]
        expected = ["pane integrale", "succo d'arancia"]
        self.assertEqual(merge(base, pc, phone), expected)
        self.assertEqual(merge(base, phone, pc), expected)

    def test_delete_vs_edit_newest_wins(self):
        base = ["a", "pane", "z"]
        deleted, edited = ["a", "z"], ["a", "pane integrale", "z"]
        del_meta = {"lines": {}, "deleted": {"pane": 100}}
        # modifica più recente della cancellazione: la riga resta (modificata)
        out = merge(base, deleted, edited, del_meta, m(**{"pane integrale": 200}))
        self.assertEqual(out, ["a", "pane integrale", "z"])
        # cancellazione più recente: la riga sparisce
        out = merge(base, deleted, edited, {"lines": {}, "deleted": {"pane": 300}},
                    m(**{"pane integrale": 200}))
        self.assertEqual(out, ["a", "z"])
        # simmetrico, scambiando i lati
        out = merge(base, edited, deleted, m(**{"pane integrale": 200}), del_meta)
        self.assertEqual(out, ["a", "pane integrale", "z"])

    def test_ambiguous_region_never_loses(self):
        # stessa zona riscritta in modo diverso e con lunghezze diverse
        out = merge(["a", "b"], ["x"], ["y", "z", "w"])
        for line in ("x", "y", "z", "w"):
            self.assertIn(line, out)

    def test_moved_line_does_not_lose_text(self):
        base = ["pane", "succo"]
        moved = ["succo", "pane"]                 # spostata nell'editor
        edited = ["pane", "succo d'arancia"]      # modificata altrove
        out = merge(base, moved, edited)
        self.assertIn("pane", out)
        self.assertTrue("succo" in out or "succo d'arancia" in out)

    def test_repeated_blank_lines(self):
        base = ["# A", "", "- [ ] x", "", "# B", "", "- [ ] y"]
        a = ["# A", "", "- [ ] x", "- [ ] x2", "", "# B", "", "- [ ] y"]
        b = ["# A", "", "- [ ] x", "", "# B", "", "- [ ] y", "- [ ] y2"]
        self.assertEqual(merge(base, a, b),
                         ["# A", "", "- [ ] x", "- [ ] x2", "", "# B", "", "- [ ] y", "- [ ] y2"])


class MergeFuzzTest(unittest.TestCase):
    """Migliaia di casi casuali (seme fisso, quindi sempre gli stessi)."""

    def test_insertions_on_both_sides_never_lost(self):
        import random
        rnd = random.Random(42)
        for _ in range(3000):
            base = [f"base{i}" for i in range(rnd.randint(0, 6))]
            a, b = list(base), list(base)
            for side, tag in ((a, "a"), (b, "b")):
                for k in range(rnd.randint(0, 3)):
                    side.insert(rnd.randint(0, len(side)), f"{tag}{k}")
            out = merge(base, a, b)
            for line in set(a) | set(b):
                self.assertIn(line, out, (base, a, b, out))
            self.assertEqual(len(out), len(set(out)), (base, a, b, out))

    def test_random_edits_do_not_crash_and_keep_untouched_lines(self):
        import random
        rnd = random.Random(7)
        for _ in range(3000):
            base = [f"base{i}" for i in range(rnd.randint(0, 6))]
            sides = []
            touched = set()
            for tag in "ab":
                s = list(base)
                for k in range(rnd.randint(0, 3)):
                    op = rnd.choice(["ins", "del", "edit"])
                    if op == "ins" or not s:
                        s.insert(rnd.randint(0, len(s)), f"{tag}{k}")
                    else:
                        i = rnd.randrange(len(s))
                        touched.add(s[i])
                        if op == "del":
                            del s[i]
                        else:
                            s[i] = s[i] + tag
                sides.append(s)
            out = merge(base, *sides)
            for line in base:
                if line not in touched:
                    self.assertIn(line, out, (base, sides, out))


class MetaTest(unittest.TestCase):
    def test_stamp_records_added_and_deleted(self):
        meta = stamp({"lines": {}, "deleted": {}}, ["a", "b"], ["a", "c"], now=10)
        self.assertEqual(meta, {"lines": {"c": 10}, "deleted": {"b": 10}})

    def test_stamp_readd_clears_deleted(self):
        meta = stamp({"lines": {}, "deleted": {"b": 5}}, ["a"], ["a", "b"], now=10)
        self.assertEqual(meta["deleted"], {})

    def test_combine_keeps_newest_and_prunes(self):
        a = {"lines": {"x": 1, "gone": 1}, "deleted": {"old": 0, "d": 50}}
        b = {"lines": {"x": 5}, "deleted": {}}
        out = combine_meta(a, b, ["x"], now=100)
        self.assertEqual(out["lines"], {"x": 5})
        self.assertIn("d", out["deleted"])

    def test_combine_forgets_very_old_deletions(self):
        out = combine_meta({"deleted": {"d": 0}}, {}, [], now=10 ** 9)
        self.assertEqual(out["deleted"], {})


if __name__ == "__main__":
    unittest.main()
