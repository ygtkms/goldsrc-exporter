import json
import re
import unittest
from pathlib import Path

from goldsrc_exporter.exporter import HELP

ROOT = Path(__file__).resolve().parent.parent
KNOWN = set(HELP) | {"goldsrc_exporter_scrape_seconds", "goldsrc_exporter_build_info"}


def metric_names(expr: str) -> set[str]:
    return set(re.findall(r"\b(goldsrc_[a-z_]+)\b", expr))


class GrafanaDashboardTest(unittest.TestCase):
    def setUp(self):
        self.dash = json.loads((ROOT / "examples" / "grafana-dashboard.json").read_text())

    def exprs(self):
        for panel in self.dash["panels"]:
            for target in panel.get("targets", []):
                yield panel["title"], target["expr"]

    def test_queries_use_real_metrics(self):
        for title, expr in self.exprs():
            names = metric_names(expr)
            self.assertTrue(names, title)
            self.assertLessEqual(names, KNOWN, f"{title}: {expr}")

    def test_queries_follow_server_variable(self):
        for title, expr in self.exprs():
            self.assertIn('server=~"$server"', expr, title)

    def test_panels_do_not_overlap(self):
        cells = set()
        for panel in self.dash["panels"]:
            g = panel["gridPos"]
            self.assertLessEqual(g["x"] + g["w"], 24, panel["title"])
            for x in range(g["x"], g["x"] + g["w"]):
                for y in range(g["y"], g["y"] + g["h"]):
                    self.assertNotIn((x, y), cells, panel["title"])
                    cells.add((x, y))

    def test_unique_ids(self):
        ids = [p["id"] for p in self.dash["panels"]]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
