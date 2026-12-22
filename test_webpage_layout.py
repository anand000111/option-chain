"""Purana "Option Chain" tab pehle jaisa hi chale — iska regression test.

Agar koi future edit purane tab ka markup / JS / IDs todta hai, ye test fail hoga.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAGE = (ROOT / "webpage.html").read_text(encoding="utf-8")
PANEL = (ROOT / "oi_panel.html").read_text(encoding="utf-8")


def ids(html):
    return re.findall(r'id="([^"]+)"', html)


def script_of(html):
    return "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))


OLD_IDS = [
    "optionChainTable", "put_call_ratio", "table-tools", "live-status",
    "quote-status", "upstox-controls", "upstox-status", "connectUpstox",
    "disconnectUpstox", "resetColumnWidths",
    "nifty_value", "banknifty_value", "finnifty_value", "sensex_value",
]

OLD_FUNCTIONS = [
    "fetchTable", "fetchQuotes", "renderPcr", "setupResizableColumns",
    "enableRowSelection", "startAutoRefresh", "resetColumnWidths",
    "saveWidths", "setColumnWidth", "resizeColumn", "updateUpstoxStatus",
    "disconnectUpstox", "formatUpdatedAt", "setLiveStatus",
]


class OldTabIntactTest(unittest.TestCase):

  def test_old_ids_present(self):
    present = set(ids(PAGE))
    for element_id in OLD_IDS:
      self.assertIn(element_id, present, element_id + " gayab hai")

  def test_old_functions_present(self):
    script = script_of(PAGE)
    for name in OLD_FUNCTIONS:
      self.assertIn("function " + name, script, name + "() gayab hai")

  def test_old_features_present(self):
    # auto refresh, drag-to-resize, row select, PCR + quotes
    self.assertIn("AUTO_REFRESH_MS", PAGE)
    self.assertIn("column-resize-handle", PAGE)
    self.assertIn("option-chain-row-selected", PAGE)
    self.assertIn('fetch("/quotes"', script_of(PAGE))
    self.assertIn('fetch("/upstox/status"', script_of(PAGE))

  def test_old_view_wrapped_not_rewritten(self):
    self.assertEqual(PAGE.count('<div id="view-option-chain"'), 1)
    self.assertEqual(PAGE.count('<div id="view-oi-structure"'), 1)
    self.assertEqual(PAGE.count('{% include "oi_panel.html" %}'), 1)
    self.assertEqual(PAGE.count('class="app-tab'), 2)
    # purana h1 aur index buttons waise hi
    self.assertIn("<h1>Option Chain Analysis</h1>", PAGE)
    self.assertEqual(PAGE.count("class=\"index-button\""), 4)

  def test_option_chain_view_is_default(self):
    # OI view default me hidden, option chain visible
    self.assertIn('<div id="view-oi-structure" class="app-view" hidden>', PAGE)
    self.assertIn('<div id="view-option-chain" class="app-view">', PAGE)
    self.assertIn('class="app-tab active"', PAGE)


class NoIdClashTest(unittest.TestCase):

  def test_panel_ids_do_not_collide(self):
    page_ids = set(ids(PAGE))
    panel_ids = set(ids(PANEL))
    clash = page_ids & panel_ids
    self.assertEqual(clash, set(), "ID clash: " + ", ".join(sorted(clash)))

  def test_panel_is_namespaced(self):
    for element_id in ids(PANEL):
      self.assertTrue(element_id.startswith(("oi-", "view-")) or element_id in ("app-tabs",),
                      element_id + " ka prefix oi- nahi hai")

  def test_no_duplicate_ids_after_include(self):
    combined = ids(PAGE) + ids(PANEL)
    duplicates = {value for value in combined if combined.count(value) > 1}
    self.assertEqual(duplicates, set())


class TemplateRenderTest(unittest.TestCase):

  def test_flask_renders_both_tabs(self):
    import main
    with main.app.test_request_context("/"):
      html = main.render_template("webpage.html")
    self.assertIn("Option Chain Analysis", html)
    self.assertIn('id="optionChainTable"', html)
    self.assertIn('id="oi-structure"', html)
    self.assertIn('id="oi-intraday"', html)
    self.assertNotIn("{% include", html)
    self.assertIn("view-option-chain", html)
    self.assertIn("view-oi-structure", html)


if __name__ == "__main__":
  unittest.main()
