import importlib.util
import itertools
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("snapshot", pathlib.Path(__file__).parents[1] / "deal_room" / "snapshot.py")
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)


def run(old, new):
	counter = itertools.count()
	previous = [{"key": f"{c}{i}", "code": c} for i, c in enumerate(old)]
	return snapshot.line_keys(previous, list(new), lambda: f"new{next(counter)}")


class LineKeys(unittest.TestCase):
	def test_same(self):
		self.assertEqual(run("AB", "AB"), ["A0", "B1"])

	def test_moved_and_added(self):
		self.assertEqual(run("AB", "CAB"), ["new0", "A0", "B1"])

	def test_removed(self):
		self.assertEqual(run("ABC", "AC"), ["A0", "C2"])

	def test_ambiguous_is_new(self):
		self.assertEqual(len(set(run("BAA", "AAB"))), 3)
		self.assertEqual(run("XAA", "AXY"), ["new0", "X0", "new1"])

	def test_empty_code(self):
		self.assertEqual(run("", [None, "A"]), ["new0", "new1"])


if __name__ == "__main__":
	unittest.main()
