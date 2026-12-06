# test_multi_period.py
import os
import sys
import unittest
import datetime
import arcpy

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts.arcpy_engines.CustomPeriodChangeCalculator import (
    _to_date_only,
    _format_date,
    _parse_period_combinations,
    _bank_code
)

class TestMultiPeriodHelpers(unittest.TestCase):
    def test_to_date_only(self):
        self.assertEqual(_to_date_only('2000-03-25'), datetime.date(2000, 3, 25))
        self.assertEqual(_to_date_only('25-03-2000'), datetime.date(2000, 3, 25))
        self.assertEqual(_to_date_only('2000'), datetime.date(2000, 1, 1))
        self.assertEqual(_to_date_only(datetime.datetime(2004, 5, 10, 12, 0)), datetime.date(2004, 5, 10))
        self.assertEqual(_to_date_only(datetime.date(2014, 1, 1)), datetime.date(2014, 1, 1))
        self.assertIsNone(_to_date_only('invalid-date'))
        self.assertIsNone(_to_date_only(None))

    def test_format_date(self):
        self.assertEqual(_format_date(datetime.date(2000, 1, 1)), '2000')
        self.assertEqual(_format_date(datetime.date(2000, 3, 25)), '2000-03-25')
        self.assertEqual(_format_date(None), '')

    def test_parse_period_combinations_list(self):
        raw_list = [['2000', '2004'], ['2004', '2008']]
        pairs = _parse_period_combinations(raw_list)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0], (datetime.date(2000, 1, 1), datetime.date(2004, 1, 1)))
        self.assertEqual(pairs[1], (datetime.date(2004, 1, 1), datetime.date(2008, 1, 1)))

    def test_parse_period_combinations_text(self):
        text = '2000 2004; 2004 2008'
        pairs = _parse_period_combinations(None, text)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0], (datetime.date(2000, 1, 1), datetime.date(2004, 1, 1)))
        self.assertEqual(pairs[1], (datetime.date(2004, 1, 1), datetime.date(2008, 1, 1)))

    def test_parse_period_combinations_quoted(self):
        text = "'2000-03-25' '2004-03-28'; '2004-03-28' '2008-04-24'"
        pairs = _parse_period_combinations(None, text)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0], (datetime.date(2000, 3, 25), datetime.date(2004, 3, 28)))
        self.assertEqual(pairs[1], (datetime.date(2004, 3, 28), datetime.date(2008, 4, 24)))

    def test_bank_code(self):
        self.assertEqual(_bank_code('Left'), 'L')
        self.assertEqual(_bank_code('LEFT BANK'), 'L')
        self.assertEqual(_bank_code('l'), 'L')
        self.assertEqual(_bank_code('Right'), 'R')
        self.assertEqual(_bank_code('RIGHT BANK'), 'R')
        self.assertEqual(_bank_code('r'), 'R')
        self.assertIsNone(_bank_code('Centerline'))
        self.assertIsNone(_bank_code(None))

    def test_presets_generation(self):
        dates = [
            datetime.date(2000, 1, 1),
            datetime.date(2004, 1, 1),
            datetime.date(2008, 1, 1),
            datetime.date(2014, 1, 1),
            datetime.date(2024, 1, 1)
        ]
        date_strs = [_format_date(d) for d in dates]

        # Consecutive
        consec = [[date_strs[i], date_strs[i+1]] for i in range(len(date_strs)-1)]
        self.assertEqual(len(consec), 4)
        self.assertEqual(consec[0], ['2000', '2004'])
        self.assertEqual(consec[-1], ['2014', '2024'])

        # To Recent
        to_recent = [[date_strs[i], date_strs[-1]] for i in range(len(date_strs)-1)]
        self.assertEqual(len(to_recent), 4)
        self.assertEqual(to_recent[0], ['2000', '2024'])
        self.assertEqual(to_recent[-1], ['2014', '2024'])

        # All Pairwise
        pairwise = [[date_strs[i], date_strs[j]] for i in range(len(date_strs)) for j in range(i+1, len(date_strs))]
        self.assertEqual(len(pairwise), 10)  # 5 * 4 / 2 = 10

if __name__ == '__main__':
    unittest.main()
