
import unittest
from datetime import datetime

# Mocking the date parser as it is in the script
def parse_date_field(date_val):
    if isinstance(date_val, datetime): return date_val
    try:
        return datetime.strptime(str(date_val), '%Y-%m-%d')
    except:
        return None

def simulated_get_most_recent_logic(data):
    """
    Simulates the logic inside get_most_recent_bank.
    data is a list of (oid, date_string)
    """
    latest_date, latest_oids = None, []
    
    for oid, date_val in data:
        current_date = parse_date_field(date_val)
        if not current_date: continue
        
        if latest_date is None or current_date > latest_date:
            latest_date = current_date
            latest_oids = [oid]
        elif current_date == latest_date:
            latest_oids.append(oid)
            
    return latest_date, latest_oids

class TestBaselineSegments(unittest.TestCase):
    def test_multiple_segments_same_date(self):
        # Data with multiple segments for the latest date (2022-10-15)
        data = [
            (1, "2020-01-01"),
            (2, "2022-10-15"),
            (3, "2022-10-15"),
            (4, "2021-05-20"),
            (5, "2022-10-15")
        ]
        latest_date, latest_oids = simulated_get_most_recent_logic(data)
        
        self.assertEqual(latest_date, datetime(2022, 10, 15))
        self.assertEqual(sorted(latest_oids), [2, 3, 5])
        self.assertEqual(len(latest_oids), 3)

    def test_single_most_recent_segment(self):
        data = [
            (1, "2020-01-01"),
            (2, "2021-10-15"),
            (3, "2022-01-01")
        ]
        latest_date, latest_oids = simulated_get_most_recent_logic(data)
        
        self.assertEqual(latest_date, datetime(2022, 1, 1))
        self.assertEqual(latest_oids, [3])

    def test_mixed_order(self):
        data = [
            (1, "2022-10-15"),
            (2, "2020-01-01"),
            (3, "2022-10-15")
        ]
        latest_date, latest_oids = simulated_get_most_recent_logic(data)
        
        self.assertEqual(latest_date, datetime(2022, 10, 15))
        self.assertEqual(sorted(latest_oids), [1, 3])

if __name__ == "__main__":
    unittest.main()
