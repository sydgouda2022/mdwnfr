import unittest
from fractions import Fraction

from mdwnfr.tables import evaluate_table, table


def formula(expression):
    return {"mode": "formula", "formula": "=" + expression}


class FormulaLimitTests(unittest.TestCase):
    def test_repeated_fractional_products_stop_before_growing_unbounded(self):
        document = table(1, 12)
        cells = document["rows"][0]
        cells[0] = formula("1/2")
        for index, column in enumerate("ABCDEFGHIJ", 1):
            cells[index] = formula(f"{column}1*{column}1")
        cells[11] = formula("AVERAGE(9999999,9999999)")
        result = evaluate_table(document)
        self.assertEqual(result[0, 7], Fraction(1, 2**128))
        self.assertIn("precision limit", result[0, 8])
        self.assertEqual(result[0, 11], 9999999)

    def test_aggregate_magnitude_and_range_cost(self):
        document = table(24, 12)
        cells = document["rows"][0]
        cells[0] = formula("SUM(9999999,1)")
        cells[1] = formula("SUM(" + ",".join(["A2:L24"] * 15) + ")")
        cells[2] = formula("SUM(A2:L24)")
        result = evaluate_table(document)
        self.assertIn("display limit", result[0, 0])
        self.assertIn("range work limit", result[0, 1])
        self.assertEqual(result[0, 2], 0)

    def test_deep_references_and_non_arithmetic_expressions(self):
        document = table(4, 12)
        for i in range(34):
            row, col = divmod(i, 12)
            next_row, next_col = divmod(i + 1, 12)
            document["rows"][row][col] = formula(chr(65 + next_col) + str(next_row + 1))
        document["rows"][3][0] = formula("len([])")
        result = evaluate_table(document)
        self.assertIn("reference depth", result[0, 0])
        self.assertIn("Unsupported formula", result[3, 0])
