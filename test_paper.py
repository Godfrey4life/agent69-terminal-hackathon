import tempfile
import unittest
from pathlib import Path

from paper import evaluate


class PaperTest(unittest.TestCase):
    def test_duplicate_sample_and_simulated_exit(self):
        row = {"price":"1","pool":"pool","mint":"mint","liquidity":"50000","volume_24h":"20000",
               "evidence":{"status":"verified","mintAuthority":None,"freezeAuthority":None}}
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory)/"paper.db"
            first = evaluate(database,{"observed_at":10,"pools":[row]})
            duplicate = evaluate(database,{"observed_at":10,"pools":[row]})
            self.assertEqual(first,duplicate)
            closed = evaluate(database,{"observed_at":11,"pools":[{**row,"price":"1.2"}]})
            self.assertEqual(closed["positions"][0]["exit_time"],11)
            self.assertGreater(float(closed["positions"][0]["pnl"]),0)
