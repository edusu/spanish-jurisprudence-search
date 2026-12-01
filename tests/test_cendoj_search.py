import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import cendoj_search
from cendoj_search import MIN_REQUEST_GAP, CendojSession, _parse, _space_requests, main

# Trimmed from a real search.action response: the first block keeps the real
# markup (title links, metadatos, summary, actions); the second has none of it.
RESULTS_HTML = """
<li class="navfiltro" data-totalhits="42" data-idtab="jurisprudencia" data-name="JURISDICCION"></li>
<div id="jurisprudenciaresults_searchresults" class="row searchresults">
<div class="row searchresult doc" id="jurisprudenciaresults_content-11918545" data-ref="11918545" data-db="AN" data-fechares="20260928" data-alertdoc="">
<div class="col-xs-12 col-sm-12 content">
<div class="title">
<a href="#" data-link="https://www.poderjudicial.es/search/AN/openDocument/1a0a59750c0169d1a0a8778d75e36f0d/20261109" onclick="markOpenedDoc($(this));openDocumentNewWindow(this);return false;" class="tooltips new-button hidden-xs" data-reference="11918545"><i class="fa fa-external-link" aria-hidden="true"></i></a><span class="separator hidden-xs">&nbsp;</span><a href="https://www.poderjudicial.es/search/AN/openDocument/1a0a59750c0169d1a0a8778d75e36f0d/20261109" id="ref-11918545" data-reference="11918545" data-roj="STSJ ICAN 3616/2026" data-fechares="20260928" data-start="1">STSJ Canarias, a 28 de septiembre de 2026 - ROJ: STSJ ICAN 3616/2026</a>
</div>
<div class="metadatos">
<ul>
<li>
<b>ECLI:ES:TSJICAN:2026:3616</b>
</li>
<li>N&ordm; de Resoluci&oacute;n: <b>1266/2026</b>
</li>
<li>Municipio: <b>Palmas de Gran Canaria (Las)</b>
</li>
<li>Ponente: <b>MARIA ROSARIO ARELLANO MARTINEZ</b>
</li>
<li>N&ordm; Recurso: <b>59/2024</b>
</li>
</ul>
</div>
<div class="summary" id="jur-summary-1">
                                   Resumen Autom&aacute;tico: <b>declarado como <font color=red>despido</font> colectivo <font color=red>nulo</font> &amp; readmisi&oacute;n</b>
</div>
</div>
<div class="col-xs-12 actions">
<div class="pull-left docactions"><ul><li><a href="#" class="tooltips">Legislaci&oacute;n</a></li></ul></div>
</div>
</div>
<div class="row searchresult doc" data-ref="22" data-db="AN" data-fechares="20231201">
<div>Second result</div>
</div>
</div>
"""


class ParseTest(unittest.TestCase):
    def test_results(self):
        r = _parse(RESULTS_HTML)
        self.assertEqual((r["total"], r["count"]), (42, 2))
        first = r["items"][0]
        self.assertEqual(first["ref"], "11918545")
        self.assertEqual(first["db"], "AN")
        self.assertEqual(first["fechares"], "20260928")
        self.assertEqual(first["url"], "https://www.poderjudicial.es/search/AN/openDocument/1a0a59750c0169d1a0a8778d75e36f0d/20261109")
        self.assertTrue(first["text"].startswith("STSJ Canarias, a 28 de septiembre de 2026 - ROJ: STSJ ICAN 3616/2026 ECLI:"))
        self.assertIn("Resumen Automático: declarado como despido colectivo nulo & readmisión", first["text"])
        self.assertIsNone(r["items"][1]["url"])
        self.assertEqual(r["items"][1]["text"], "Second result")

    def test_structured_fields(self):
        first, second = _parse(RESULTS_HTML)["items"]
        expected = {
                "roj": "STSJ ICAN 3616/2026",
                "ecli": "ECLI:ES:TSJICAN:2026:3616",
                "organo": "STSJ Canarias",
                "ponente": "MARIA ROSARIO ARELLANO MARTINEZ",
                "n_resolucion": "1266/2026",
                "n_recurso": "59/2024",
                "municipio": "Palmas de Gran Canaria (Las)",
                "resumen": "declarado como despido colectivo nulo & readmisión",
        }
        for key, value in expected.items():
            self.assertEqual(first[key], value, key)
            self.assertIsNone(second[key], key)

    def test_search_rejected(self):
        r = _parse("<p>La búsqueda no es válida</p>", body="action=query&TEXT=x")
        self.assertEqual(r["error"], "search_rejected")
        self.assertIn("--ui", r["message"])
        self.assertEqual(r["sent_body"], "action=query&TEXT=x")

    def test_error_page(self):
        r = _parse("<h1>Vaya, algo ha salido mal</h1>")
        self.assertEqual(r["error"], "server_error_or_waf")


class HttpBodyTest(unittest.TestCase):
    def test_wire_format(self):
        sent = []

        class FakeOpener:
            def open(self, req, timeout):
                sent.append(req.data.decode())
                return io.BytesIO(b"")

        s = CendojSession()
        s.opener = FakeOpener()
        with mock.patch.object(cendoj_search, "_space_requests"):
            s.search(
                "despido nulo (art. 55) a+b/c ñ",
                jurisdiccion=["CIVIL", "SOCIAL"],
                comunidad="CASTILLA_Y_LEÓN",
                tipo_resolucion=["SENTENCIA", "SENTENCIA_OTRAS", "ACUERDO"],
                tipo_organo=["TSJ", "AP"],
                fecha_desde="01/01/2020",
                fecha_hasta="31/12/2024",
                roj="STSJ ICAN 287/2026",
                ecli="ECLI:ES:TSJICAN:2024:913",
                ponente="José María Pérez",
                start=21,
                per_page=20,
                sort="IP_TIPOORGANO:alphabetical",
            )
        # Literal parens and '+' spaces as the portal page sends them; SUBTIPORESOLUCION and
        # TIPOORGANOPUB match what it sent for --tipo-resolucion SENTENCIA --tipo-organo TSJ.
        self.assertEqual(
            sent[0],
            "action=query&"
            "sort=IP_TIPOORGANO%3Aalphabetical&"
            "recordsPerPage=20&"
            "databasematch=AN&"
            "start=21&"
            "TEXT=despido+nulo+(art.+55)+a%2Bb%2Fc+%C3%B1&"
            "JURISDICCION=%7CCIVIL%7C%7CSOCIAL%7C&"
            "VALUESCOMUNIDAD=CASTILLA_Y_LE%C3%93N(C)+%7C+&"
            "SUBTIPORESOLUCION=SENTENCIA+CASACION%7CSENTENCIA+OTRAS%7CACUERDO&"
            "TIPOORGANOPUB=%7C31%7C31201202%7C33%7C34%7C%7C37%7C&"
            "FECHARESOLUCIONDESDE=01%2F01%2F2020&"
            "FECHARESOLUCIONHASTA=31%2F12%2F2024&"
            "ROJ=STSJ+ICAN+287%2F2026&"
            "ECLI=ECLI%3AES%3ATSJICAN%3A2024%3A913&"
            "PONENTE=Jos%C3%A9+Mar%C3%ADa+P%C3%A9rez",
        )


class SpaceRequestsTest(unittest.TestCase):
    def run_at(self, now, state):
        with mock.patch.object(cendoj_search, "LAST_REQUEST_FILE", state), \
                mock.patch.object(cendoj_search.time, "time", return_value=now), \
                mock.patch.object(cendoj_search.time, "sleep") as sleep, \
                redirect_stderr(io.StringIO()):
            _space_requests()
        return [c.args[0] for c in sleep.call_args_list]

    def test_waits_for_the_remainder_and_records(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "last"
            self.assertEqual(self.run_at(1000.0, state), [])
            self.assertEqual(float(state.read_text()), 1000.0)
            self.assertEqual(self.run_at(1002.0, state), [MIN_REQUEST_GAP - 2])
            self.assertEqual(self.run_at(1002.0 + MIN_REQUEST_GAP, state), [])

    def test_bad_state_never_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "last"
            state.write_text("garbage")
            self.assertEqual(self.run_at(1000.0, state), [])
            state.write_text("1e300")
            self.assertEqual(self.run_at(1000.0, state), [MIN_REQUEST_GAP])
            self.assertEqual(self.run_at(1000.0, Path(d) / "missing" / "last"), [])


class ArgsTest(unittest.TestCase):
    """Argument errors exit before any network or browser call."""

    def assertRejected(self, argv):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            main(argv)
        self.assertEqual(cm.exception.code, 2)

    def test_start_must_be_a_page_boundary(self):
        self.assertRejected(["--ecli", "ECLI:ES:TS:2014:3877", "--start", "5"])
        self.assertRejected(["--ecli", "ECLI:ES:TS:2014:3877", "--start", "11", "--per-page", "20"])
        self.assertRejected(["--ecli", "ECLI:ES:TS:2014:3877", "--start", "0"])

    def test_start_within_portal_cap(self):
        self.assertRejected(["--ecli", "ECLI:ES:TS:2014:3877", "--start", "201"])

    def test_filter_choices(self):
        self.assertRejected(["--ecli", "ECLI:ES:TS:2014:3877", "--tipo-resolucion", "sentencia"])
        self.assertRejected(["--ecli", "ECLI:ES:TS:2014:3877", "--tipo-organo", "JUZGADO"])

    def test_fetch_url_and_out(self):
        url = "https://www.poderjudicial.es/search/AN/openDocument/1a0a59750c0169d1a0a8778d75e36f0d/20261109"
        self.assertRejected(["--fetch", url])
        self.assertRejected(["--fetch", url.replace("www.poderjudicial.es", "evil.example"), "--out", "x"])
        self.assertRejected(["--fetch", url + "/../../x", "--out", "x"])
        self.assertRejected(["--fetch", "https://www.poderjudicial.es/search/indexAN.jsp", "--out", "x"])


if __name__ == "__main__":
    unittest.main()
