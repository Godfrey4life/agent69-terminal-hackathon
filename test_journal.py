import tempfile
import unittest
from pathlib import Path

from journal import record


class JournalTest(unittest.TestCase):
    def test_restart_deduplication_and_transition(self):
        market = {"pool":"pool","mint":"mint","liquidity":"50000","volume_24h":"20000",
                  "evidence":{"status":"verified","mintAuthority":None,"freezeAuthority":None}}
        research = {"status":"available","pool":"pool","observed_at":10,"summary":"Observed evidence"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"journal.db"
            first = record(path,{"observed_at":10,"pools":[market],"research":research})
            self.assertEqual(first["alerts"][0]["kind"],"watchlist_added")
            later = record(path,{"observed_at":11,"pools":[market],"research":research})
            self.assertEqual(len(later["alerts"]),1)
            self.assertEqual(later["decisions"],[research])
            removed = record(path,{"observed_at":12,"pools":[{**market,"liquidity":"1"}]})
            self.assertEqual(removed["watchlist"],[])
            self.assertEqual(removed["alerts"][0]["kind"],"watchlist_removed")
            self.assertEqual(record(path,{"observed_at":11,"pools":[market]}),removed)
