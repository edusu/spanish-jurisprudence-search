import unittest

from cendoj_search import CendojSession, _enc

RESULTS_HTML = """
<div class="searchresults" data-totalhits="42">
  <div class="row searchresult doc" data-ref="11941818" data-db="AN" data-fechares="20240315">
    <div class="col-xs-12 title">
      <a href="#" data-link="https://www.poderjudicial.es/search/AN/openDocument/abc123/20240320">STSJ ICAN 913/2024</a>
    </div>
    <div class="col-xs-12 summary"><div class="inner">Despido nulo &amp; tutela</div></div>
  </div>
  <div class="row searchresult doc" data-ref="22" data-db="AN" data-fechares="20231201">
    <div>Second result</div>
  </div>
</div>
"""


class ParseTest(unittest.TestCase):
    def test_results(self):
        r = CendojSession._parse(RESULTS_HTML)
        self.assertEqual((r["total"], r["count"]), (42, 2))
        first = r["items"][0]
        self.assertEqual(first["ref"], "11941818")
        self.assertEqual(first["db"], "AN")
        self.assertEqual(first["fechares"], "20240315")
        self.assertEqual(first["url"], "https://www.poderjudicial.es/search/AN/openDocument/abc123/20240320")
        self.assertEqual(first["text"], "STSJ ICAN 913/2024 Despido nulo & tutela")
        self.assertIsNone(r["items"][1]["url"])
        self.assertEqual(r["items"][1]["text"], "Second result")

    def test_search_rejected(self):
        r = CendojSession._parse("<p>La búsqueda no es válida</p>", body="action=query&TEXT=x")
        self.assertEqual(r["error"], "search_rejected")
        self.assertIn("--ui", r["message"])
        self.assertEqual(r["sent_body"], "action=query&TEXT=x")

    def test_error_page(self):
        r = CendojSession._parse("<h1>Vaya, algo ha salido mal</h1>")
        self.assertEqual(r["error"], "server_error_or_waf")


class EncTest(unittest.TestCase):
    def test_literal_parens_and_plus_spaces(self):
        self.assertEqual(_enc("CANARIAS(C) | "), "CANARIAS(C)+%7C+")
        self.assertEqual(_enc("despido nulo"), "despido+nulo")


if __name__ == "__main__":
    unittest.main()
