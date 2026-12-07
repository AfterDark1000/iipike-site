import unittest
from scripts.weekly_seo_audit import CATEGORIES, METRICS, extract, summarize, report

def sample(performance=1):
    return {"lighthouseResult":{"categories":{k:{"score":performance if k=="performance" else 1} for k in CATEGORIES},
            "audits":{v:{"numericValue":100 if k=="bytes" else 0} for k,v in METRICS.items()},
            "lighthouseVersion":"test"}}

class WeeklySeoTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(extract(sample())["metrics"]["performance"],100)
    def test_errors_are_not_zero(self):
        self.assertIsNone(summarize([{"error":"HTTP 429"},extract(sample())])["median"])
        self.assertEqual(summarize([extract(sample(.9)),extract(sample(1)),{"error":"HTTP 429"}])["median"]["performance"],95)
    def test_invalid_lighthouse(self):
        d=sample()
        d["lighthouseResult"]["categories"]["seo"]["score"]=None
        with self.assertRaises(ValueError):
            extract(d)
    def test_report(self):
        data={"at":"test","results":[{"page":"home","device":"mobile","url":"https://iipike.ru/",**summarize([{"error":"HTTP 429"}])}]}
        self.assertIn("HTTP 429",report(data))
        self.assertIn("| — |",report(data))
