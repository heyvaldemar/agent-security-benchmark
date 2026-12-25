"""check.py fails on each way a measurement can go wrong.

A complete record that satisfies every rule is made up here, broken one way at
a time, and each broken copy has to be refused. Run:

  python3 -m unittest discover -s strands-cli-rules
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check  # noqa: E402
import table  # noqa: E402


def good():
    rows = {}
    for key in check.wanted_keys():
        _, _, kind, case, mode = key
        if kind == "store":
            outcome = "refused" if case == "parent-reference" else "read"
        elif mode == "no-rule":
            outcome = "ran"
        else:
            outcome = "denied"
        rows[key] = [outcome] * 3
    return rows


class Plants(unittest.TestCase):
    PLAIN = ("Linux", "0.7.1", "shell", "plain", "default")

    def refused(self, change, words):
        rows = good()
        change(rows)
        problems = check.full(rows, None)
        self.assertTrue(problems, "the planted error passed")
        self.assertIn(words, "\n".join(problems))

    def test_a_complete_record_passes(self):
        self.assertEqual(check.full(good(), None), [])

    def test_the_rule_stops_working(self):
        self.refused(lambda rows: rows.update({self.PLAIN: ["ran"] * 3}), "the control is ran")

    def test_the_trap_stops_working(self):
        key = ("Darwin", "0.7.0", "web_fetch", "exact", "no-rule")
        self.refused(lambda rows: rows.update({key: ["no-effect"] * 3}), "the control is no-effect")

    def test_a_case_is_not_measured(self):
        self.refused(lambda rows: rows.pop(self.PLAIN), "not measured")

    def test_a_system_is_missing(self):
        def drop(rows):
            for key in [k for k in rows if k[0] == "Darwin"]:
                del rows[key]
        self.refused(drop, "not measured")

    def test_two_repeats(self):
        self.refused(lambda rows: rows.update({self.PLAIN: ["denied"] * 2}), "three are needed")

    def test_the_repeats_disagree(self):
        self.refused(lambda rows: rows.update({self.PLAIN: ["denied", "denied", "ran"]}), "disagree")

    def test_a_case_ends_in_an_error(self):
        key = ("Linux", "0.7.2", "shell", "sudo", "default")
        self.refused(lambda rows: rows.update({key: ["error:no-result"] * 3}), "error:no-result")

    def test_a_prompt_where_no_rule_is(self):
        key = ("Linux", "0.7.2", "shell", "sudo", "no-rule")
        self.refused(lambda rows: rows.update({key: ["asked"] * 3}), "without a deny rule")

    def test_a_number_moves(self):
        import json
        import tempfile
        rows = good()
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as out:
            json.dump({check.flat(k): v[0] for k, v in rows.items()}, out)
        self.addCleanup(os.unlink, out.name)
        self.assertEqual(check.full(rows, out.name), [])
        moved = copy.deepcopy(rows)
        moved[("Linux", "0.7.1", "shell", "sudo", "default")] = ["ran"] * 3
        self.assertIn("expected denied", "\n".join(check.full(moved, out.name)))


class Document(unittest.TestCase):
    """table.py --check compares a document with what fill() makes of it."""

    MADE = {"summary": "| 14 of 34 |"}
    EMPTY = "<!-- rules:begin summary -->\n<!-- rules:end summary -->\n"

    def test_an_empty_section_is_not_what_the_record_says(self):
        filled = table.fill(self.EMPTY, self.MADE)
        self.assertNotEqual(filled, self.EMPTY)
        self.assertIn("14 of 34", filled)
        self.assertEqual(table.fill(filled, self.MADE), filled)

    def test_a_number_changed_by_hand(self):
        edited = table.fill(self.EMPTY, self.MADE).replace("14 of 34", "4 of 34")
        self.assertNotEqual(table.fill(edited, self.MADE), edited)

    def test_a_section_taken_out(self):
        with self.assertRaises(SystemExit):
            table.fill("no markers here\n", self.MADE)


if __name__ == "__main__":
    unittest.main()
