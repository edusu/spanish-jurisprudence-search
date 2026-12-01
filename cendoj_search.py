#!/usr/bin/env python3
"""CENDOJ jurisprudence search over the internal Struts/IDOL `search.action` endpoint.

The official Spanish jurisprudence database at poderjudicial.es exposes no
public REST API. Two modes share the same arguments and JSON output:

- Plain HTTP (default): posts the form body directly. Works for identifier
  lookups (--ecli, --roj); the portal rejects free-text searches sent this way
  even when the body is byte-identical to the browser's.
- Browser: drives the portal's own search form in a real browser through
  `playwright-cli` and parses the `search.action` response it triggers. Used
  automatically for free-text queries; --ui forces it for lookups. The browser
  session is left open for document fetches and later searches.

--fetch downloads one result document (PDF) through that browser session.

Usage:
    cendoj_search.py "violencia género extinción" --jurisdiccion SOCIAL --comunidad CANARIAS
    cendoj_search.py --ecli "ECLI:ES:TSJICAN:2024:913"
    cendoj_search.py --roj "STSJ ICAN 287/2026"
    cendoj_search.py --fetch "https://www.poderjudicial.es/search/AN/openDocument/<id>/<date>" --out ./docs

Output: JSON to stdout with `total` and `items[]` (each: ref, db, fechares, url,
roj, ecli, organo, ponente, n_resolucion, n_recurso, municipio, resumen, text).
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import re
import shutil
import subprocess
import sys
import time
from base64 import b64decode
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib import request
from urllib.parse import quote, urlsplit

BASE = "https://www.poderjudicial.es/search"
_u = urlsplit(BASE)
ORIGIN = f"{_u.scheme}://{_u.netloc}"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)

SORTS = (
    "IN_FECHARESOLUCION:decreasing",
    "IN_FECHARESOLUCION:increasing",
    "IN_FECHAENTRADA:numberdecreasing",
    "IP_TIPOORGANO:alphabetical",
    "IP_TIPOORGANO:reversealphabetical",
    "Relevance",
)
JURISDICCIONES = {"CIVIL", "PENAL", "CONTENCIOSO", "SOCIAL", "MILITAR", "ESPECIAL"}
COMUNIDADES = {
    "CANARIAS", "MADRID", "CATALUÑA", "ANDALUCÍA", "ARAGÓN", "ASTURIAS",
    "BALEARES", "CANTABRIA", "CASTILLA_LA_MANCHA", "CASTILLA_Y_LEÓN",
    "CEUTA", "COMUNIDAD_VALENCIANA", "EXTREMADURA", "GALICIA", "LA_RIOJA",
    "MELILLA", "MURCIA", "NAVARRA", "PAÍS_VASCO",
}
# Tipo de resolución checkbox -> the SUBTIPORESOLUCION leaf values the page sends for it.
TIPOS_RESOLUCION = {
    "AUTO": ("AUTO ACLARATORIO", "AUTO ADMISION", "AUTO INADMISION", "AUTO OTROS"),
    "AUTO_ACLARATORIO": ("AUTO ACLARATORIO",),
    "AUTO_RECURSO": ("AUTO ADMISION", "AUTO INADMISION"),
    "AUTO_ADMISION": ("AUTO ADMISION",),
    "AUTO_INADMISION": ("AUTO INADMISION",),
    "AUTO_OTROS": ("AUTO OTROS",),
    "SENTENCIA": ("SENTENCIA CASACION", "SENTENCIA OTRAS"),
    "SENTENCIA_CASACION": ("SENTENCIA CASACION",),
    "SENTENCIA_OTRAS": ("SENTENCIA OTRAS",),
    "ACUERDO": ("ACUERDO",),
}
# Tipo de órgano -> option value of the portal's TIPOORGANOPUB select.
TIPOS_ORGANO = {
    "TS": "11|12|13|14|15|16",
    "AN": "22|2264|23|24|25|26|27|28|29",
    "TSJ": "31|31201202|33|34",
    "AP": "37",
    "JPI": "42",
    "JPII": "41",
    "JI": "43",
    "JCA": "45",
    "JSO": "44",
    "JP": "51",
    "JM": "47",
    "JVM": "48",
    "JMEN": "53",
    "JVP": "52",
}
# The portal never returns more than this many results for one query.
MAX_RESULTS = 200
# Consecutive search/document requests, across invocations, are kept at least this many
# seconds apart; the time of the last one is shared through LAST_REQUEST_FILE.
MIN_REQUEST_GAP = 5
# Kept under the home directory, not the shared temp dir, where another local user could plant a symlink at this path.
LAST_REQUEST_FILE = Path.home() / ".cache" / "cendoj_search" / "last_request"
DOC_URL = re.compile(rf"{re.escape(BASE)}/[A-Z]+/openDocument/([0-9a-f]{{32}})/\d{{8}}")


def _enc(s: str) -> str:
    """Wire-format encoder.

    Two non-obvious requirements observed when capturing the real XHR:
    - Parens '(' ')' must stay literal — IDOL parses them as syntax inside
      VALUESCOMUNIDAD; if percent-encoded the search is rejected as invalid.
    - Spaces must be '+' (form-urlencoded), not '%20' (which `urllib.quote`
      emits by default). Same: '%20' triggers "búsqueda no es válida".
    Everything else (including ':' inside `sort`) is encoded normally.
    """
    return quote(s, safe="()").replace("%20", "+")


def _space_requests() -> None:
    """Sleep until MIN_REQUEST_GAP seconds have passed since the last portal request, then record this one."""
    try:
        wait = float(LAST_REQUEST_FILE.read_text()) + MIN_REQUEST_GAP - time.time()
    except (OSError, ValueError):
        wait = 0
    if wait > 0:
        # Capped so a timestamp from the future (clock change, corrupt file) never stalls a search.
        wait = min(wait, MIN_REQUEST_GAP)
        print(f"waiting {wait:.1f}s between portal requests", file=sys.stderr)
        time.sleep(wait)
    try:
        LAST_REQUEST_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        LAST_REQUEST_FILE.write_text(str(time.time()))
    except OSError:
        pass


class CendojSession:
    def __init__(self) -> None:
        cj = http.cookiejar.CookieJar()
        self.opener = request.build_opener(request.HTTPCookieProcessor(cj))
        self.opener.addheaders = [("User-Agent", UA)]
        self._bootstrapped = False

    def bootstrap(self) -> None:
        with self.opener.open(f"{BASE}/indexAN.jsp", timeout=15) as r:
            r.read()
        self._bootstrapped = True

    def search(
        self,
        text: str,
        *,
        jurisdiccion: str | list[str] | None = None,
        comunidad: str | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        roj: str | None = None,
        ecli: str | None = None,
        ponente: str | None = None,
        tipo_resolucion: list[str] | None = None,
        tipo_organo: list[str] | None = None,
        start: int = 1,
        per_page: int = 10,
        sort: str = "IN_FECHARESOLUCION:decreasing",
    ) -> dict:
        if not self._bootstrapped:
            self.bootstrap()

        parts = [
            "action=query",
            f"sort={_enc(sort)}",
            f"recordsPerPage={per_page}",
            "databasematch=AN",
            f"start={start}",
            f"TEXT={_enc(text)}",
        ]
        if jurisdiccion:
            vals = [jurisdiccion] if isinstance(jurisdiccion, str) else list(jurisdiccion)
            for v in vals:
                if v not in JURISDICCIONES:
                    raise ValueError(f"jurisdiccion must be one of {JURISDICCIONES}, got {v!r}")
            parts.append(f"JURISDICCION={_enc(''.join(f'|{v}|' for v in vals))}")
        if comunidad:
            if comunidad not in COMUNIDADES:
                raise ValueError(f"comunidad must be one of {COMUNIDADES}, got {comunidad!r}")
            # Wire format observed: "CANARIAS(C) | "  (name + "(C)" + space + "|" + trailing space)
            parts.append(f"VALUESCOMUNIDAD={_enc(comunidad + '(C) | ')}")
        if tipo_resolucion:
            leaves = dict.fromkeys(v for t in tipo_resolucion for v in TIPOS_RESOLUCION[t])
            parts.append(f"SUBTIPORESOLUCION={_enc('|'.join(leaves))}")
        if tipo_organo:
            # Like the page's parseForm: each selected option wrapped in its own pipes.
            parts.append(f"TIPOORGANOPUB={_enc(''.join(f'|{TIPOS_ORGANO[o]}|' for o in tipo_organo))}")
        for key, value in (
            ("FECHARESOLUCIONDESDE", fecha_desde),
            ("FECHARESOLUCIONHASTA", fecha_hasta),
            ("ROJ", roj),
            ("ECLI", ecli),
            ("PONENTE", ponente),
        ):
            if value:
                parts.append(f"{key}={_enc(value)}")

        body = "&".join(parts).encode("utf-8")

        req = request.Request(
            f"{BASE}/search.action",
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "text/html, */*; q=0.01",
                "Referer": f"{BASE}/indexAN.jsp",
                "Origin": ORIGIN,
            },
        )
        _space_requests()
        with self.opener.open(req, timeout=20) as r:
            html = r.read().decode("utf-8", errors="replace")

        return self._parse(html, body=body.decode())

    @staticmethod
    def _parse(html: str, *, body: str = "") -> dict:
        if "búsqueda no es válida" in html:
            return {
                "error": "search_rejected",
                "message": (
                    "The portal rejects free-text searches that its own page did not issue. "
                    "Rerun with --ui."
                ),
                "sent_body": body,
            }
        if "algo ha salido mal" in html or 'class="errorMessage"' in html:
            return {
                "error": "server_error_or_waf",
                "message": "The server returned its generic error page (probably WAF/rate limit). Wait a few minutes.",
            }

        total_m = re.search(r'data-totalhits="(\d+)"', html)
        total = int(total_m.group(1)) if total_m else 0

        items = []
        for m in _iter_doc_blocks(html):
            attrs = m["attrs"]
            inner = m["inner"]
            link_m = re.search(r'data-link="([^"]+)"', inner)
            url = link_m.group(1) if link_m else None
            items.append(
                {
                    "ref": attrs.get("data-ref"),
                    "db": attrs.get("data-db"),
                    "fechares": attrs.get("data-fechares"),
                    "url": url,
                    **_doc_fields(inner),
                    "text": _strip_html(inner),
                }
            )

        return {"total": total, "count": len(items), "items": items}


def _iter_doc_blocks(html: str):
    """Yield each `<div class="row searchresult doc" ...>...</div>` block.

    Uses a small state machine over the marker `class="row searchresult doc"`,
    counting nested <div> tags to find the matching close. This is more robust
    than regex on the closing tag because the body may itself contain nested divs.
    """
    pattern = re.compile(r'<div\s+class="row searchresult doc"([^>]*)>')
    for opening in pattern.finditer(html):
        attrs_str = opening.group(1)
        attrs = dict(re.findall(r'(\w[\w-]*)="([^"]*)"', attrs_str))
        i = opening.end()
        depth = 1
        n = len(html)
        while i < n and depth > 0:
            next_open = html.find("<div", i)
            next_close = html.find("</div>", i)
            if next_close == -1:
                break
            if next_open != -1 and next_open < next_close:
                depth += 1
                i = next_open + 4
            else:
                depth -= 1
                if depth == 0:
                    yield {"attrs": attrs, "inner": html[opening.end() : next_close]}
                    break
                i = next_close + 6


_META_KEYS = {
    "Nº de Resolución:": "n_resolucion",
    "Municipio:": "municipio",
    "Ponente:": "ponente",
    "Nº Recurso:": "n_recurso",
}


def _doc_fields(inner: str) -> dict:
    """Structured fields of one result block; a field the block lacks is None.

    The title link carries `data-roj` and reads "STSJ Canarias, a 28 de ...";
    `div.metadatos` lists "Label: <b>value</b>" items (the ECLI item has no
    label); `div.summary` is "Resumen Automático: <b>...</b>".
    """
    fields = dict.fromkeys(
        ("roj", "ecli", "organo", "ponente", "n_resolucion", "n_recurso", "municipio", "resumen")
    )
    title = re.search(r'<a [^>]*\bdata-roj="([^"]*)"[^>]*>([^<]*)</a>', inner)
    if title:
        fields["roj"] = unescape(title.group(1)) or None
        organo = re.match(r"\s*(.+?), a \d", unescape(title.group(2)))
        fields["organo"] = organo.group(1) if organo else None
    meta = re.search(r'<div class="metadatos">(.*?)</div>', inner, re.S)
    for label, value in re.findall(r"<li>([^<]*)<b>(.*?)</b>", meta.group(1) if meta else ""):
        label, value = unescape(label).strip(), _strip_html(value)
        if not label and value.startswith("ECLI:"):
            fields["ecli"] = value
        elif label in _META_KEYS:
            fields[_META_KEYS[label]] = value or None
    summary = re.search(r'<div class="summary"[^>]*>[^<]*<b>(.*?)</b>', inner, re.S)
    if summary:
        fields["resumen"] = _strip_html(summary.group(1)) or None
    return fields


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self.parts)).strip()


def _strip_html(html: str) -> str:
    p = _TextExtractor()
    p.feed(html)
    return p.text()


INDEX_URL = f"{BASE}/indexAN.jsp"

# Runs in the portal page. The widgets are set through the page's own handlers
# (multiselect API, checkbox onclick) so the page builds JURISDICCION and
# VALUESCOMUNIDAD itself, exactly as for a user click.
_UI_FORM_JS = """() => {
  const p = __PARAMS__, f = (id) => document.getElementById('frmBusquedajurisprudencia_' + id);
  document.getElementById('modalAvisoLegal')?.remove();
  document.querySelector('.modal-backdrop')?.remove();
  document.body.classList.remove('modal-open');
  for (const [k, v] of Object.entries(p.fields)) f(k).value = v;
  if (p.jurisdiccion.length) $(f('JURISDICCION')).multiselect('select', p.jurisdiccion);
  if (p.tipo_organo.length) $(f('TIPOORGANOPUB')).multiselect('select', p.tipo_organo);
  for (const t of p.tipo_resolucion) {
    const cb = document.getElementById('chk' + t);
    if (!cb) throw new Error('tipo de resolucion checkbox not found: ' + t);
    if (!cb.checked) cb.click();
  }
  if (p.comunidad) {
    const cb = document.getElementById('chkCOM_' + p.comunidad);
    if (!cb) throw new Error('comunidad checkbox not found: ' + p.comunidad);
    if (!cb.checked) cb.click();
  }
  return 'ok';
}"""

_UI_INVALID_FIELDS_JS = (
    "() => [...document.querySelectorAll('#frmBusquedajurisprudencia .error')].map(e => e.id).join(',')"
)


def _pw(*args: str) -> str:
    r = subprocess.run(["playwright-cli", "--raw", *args], capture_output=True, text=True, timeout=90)
    if r.returncode:
        raise RuntimeError(f"playwright-cli {args[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout


def _search_requests() -> dict[str, int | None]:
    """Map request number -> HTTP status (None while pending) for search.action calls."""
    found = re.findall(
        r"^(\d+)\. \[POST\] \S*/search\.action(?: => \[(\d+)\])?", _pw("requests"), re.M
    )
    return {n: int(status) if status else None for n, status in found}


def _await_query(seen: set[str]) -> dict | None:
    """Wait for the page's next `action=query` search.action response and parse it.

    Returns None if none arrives within 30 seconds.
    """
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        time.sleep(0.5)
        for n, status in _search_requests().items():
            if n in seen or status is None:
                continue
            seen.add(n)
            # The page fires other search.action calls (e.g. queryLastSentences); ours is action=query.
            body = _pw("request-body", n)
            if not body.startswith("action=query&"):
                continue
            if status >= 400:
                return {
                    "error": "server_error_or_waf",
                    "status": status,
                    "message": "The portal answered the search with an HTTP error (probably WAF/rate limit). Wait a few minutes.",
                }
            result = CendojSession._parse(_pw("response-body", n), body=body)
            if result.get("error") == "search_rejected":
                result["message"] = "The portal rejected the search its own form issued; check the filter values."
            return result
    return None


def ui_search(
    text: str,
    *,
    jurisdiccion: list[str] | None = None,
    comunidad: str | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    roj: str | None = None,
    ecli: str | None = None,
    ponente: str | None = None,
    tipo_resolucion: list[str] | None = None,
    tipo_organo: list[str] | None = None,
    start: int = 1,
    per_page: int = 10,
    sort: str = "IN_FECHARESOLUCION:decreasing",
) -> dict:
    """Run the search through the portal's own form in the playwright-cli browser.

    A `start` past the first page submits the form, then moves through the
    page's own paginator (`goToPage`), because the form submit always resets
    the offset to 1.
    """
    # A finished search hides the form, so every query starts from a fresh page.
    try:
        _pw("goto", INDEX_URL)
    except RuntimeError:
        _pw("open", INDEX_URL)

    fields = {
        key: value
        for key, value in (
            ("FECHARESOLUCIONDESDE", fecha_desde),
            ("FECHARESOLUCIONHASTA", fecha_hasta),
            ("ROJ", roj),
            ("ECLI", ecli),
            ("PONENTE", ponente),
        )
        if value
    }
    fields.update(sort=sort, recordsPerPage=str(per_page))
    params = {
        "fields": fields,
        "jurisdiccion": jurisdiccion or [],
        "comunidad": comunidad,
        "tipo_resolucion": [t.replace("_", "") for t in tipo_resolucion or []],
        "tipo_organo": [TIPOS_ORGANO[o] for o in tipo_organo or []],
    }
    _pw("eval", _UI_FORM_JS.replace("__PARAMS__", json.dumps(params)))
    if text:
        _pw("fill", "#frmBusquedajurisprudencia_TEXT", text)

    seen = set(_search_requests())
    _space_requests()
    _pw("click", "#srcjur_search")
    result = _await_query(seen)
    if result is None:
        invalid = json.loads(_pw("eval", _UI_INVALID_FIELDS_JS) or '""')
        return {
            "error": "ui_no_response",
            "message": "No search request was observed after clicking Buscar."
            + (f" The page flagged these fields as invalid: {invalid}" if invalid else ""),
        }
    if start == 1 or "error" in result:
        return result
    # The paginator only reaches the first MAX_RESULTS hits; past them there is nothing to fetch.
    if start > min(result["total"], MAX_RESULTS):
        return {"total": result["total"], "count": 0, "items": []}

    seen = set(_search_requests())
    page = (start - 1) // per_page + 1
    _space_requests()
    _pw("eval", f"() => {{ goToPage('jurisprudencia', {json.dumps(page)}); return 'ok'; }}")
    return _await_query(seen) or {
        "error": "ui_no_response",
        "message": f"No search request was observed after moving to page {page}.",
    }


def fetch_document(url: str, out_dir: str) -> dict:
    """Download one result document through the browser session and save it as a PDF.

    The document endpoint is session-bound, so the bytes are fetched from the
    portal page's own context; a portal page is opened first if needed.
    """
    try:
        href = json.loads(_pw("eval", "() => location.href"))
    except RuntimeError:
        _pw("open", INDEX_URL)
        href = INDEX_URL
    if not href.startswith(BASE):
        _pw("goto", INDEX_URL)

    js = (
        "async () => { const r = await fetch(" + json.dumps(url) + ", {credentials: 'include'});"
        " const b = new Uint8Array(await r.arrayBuffer()); let s = '';"
        " for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));"
        " return {status: r.status, type: r.headers.get('content-type'), b64: btoa(s)}; }"
    )
    _space_requests()
    got = json.loads(_pw("eval", js))
    data = b64decode(got["b64"])
    if not data.startswith(b"%PDF-"):
        return {
            "error": "not_a_pdf",
            "status": got["status"],
            "content_type": got["type"],
            "message": "The portal did not return a PDF (an HTTP 500 or error page usually means WAF/rate limit; wait a few minutes).",
        }

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pdf = out / f"{DOC_URL.fullmatch(url).group(1)}.pdf"
    pdf.write_bytes(data)
    result = {"pdf": str(pdf), "bytes": len(data), "text": None}
    if shutil.which("pdftotext"):
        txt = pdf.with_suffix(".txt")
        r = subprocess.run(["pdftotext", str(pdf), str(txt)], capture_output=True, text=True, timeout=60)
        if r.returncode:
            result["pdftotext_error"] = (r.stderr or r.stdout).strip()[:300]
        else:
            result["text"] = str(txt)
    return result


def _date(s: str) -> str:
    try:
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", s):
            datetime.strptime(s, "%d/%m/%Y")
            return s
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"expected a valid dd/mm/yyyy date, got {s!r}")


def _doc_url(s: str) -> str:
    if DOC_URL.fullmatch(s):
        return s
    raise argparse.ArgumentTypeError(f"expected a {BASE}/<db>/openDocument/<32 hex>/<yyyymmdd> URL, got {s!r}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=(
            "Search Spanish jurisprudence at CENDOJ (Poder Judicial). "
            "Returns JSON. Respects rate limits — there's a WAF that blocks "
            "after a few rapid requests from the same IP."
        ),
    )
    p.add_argument("query", nargs="?", default="", help="free-text query (always runs in the browser via playwright-cli)")
    p.add_argument(
        "-j",
        "--jurisdiccion",
        choices=sorted(JURISDICCIONES),
        action="append",
        help="filter by jurisdicción (repeatable for multiple)",
    )
    p.add_argument(
        "-c",
        "--comunidad",
        choices=sorted(COMUNIDADES),
        metavar="COMUNIDAD",
        help="autonomous community (e.g. CANARIAS, MADRID, CATALUÑA)",
    )
    p.add_argument("--desde", type=_date, help="date from (dd/mm/yyyy)")
    p.add_argument("--hasta", type=_date, help="date to (dd/mm/yyyy)")
    p.add_argument("--roj", help="exact ROJ (e.g. 'STSJ ICAN 287/2026')")
    p.add_argument("--ecli", help="exact ECLI (e.g. 'ECLI:ES:TS:2014:3877')")
    p.add_argument("--ponente", help="ponente name substring")
    p.add_argument(
        "--tipo-resolucion",
        choices=list(TIPOS_RESOLUCION),
        action="append",
        help="tipo de resolución (repeatable)",
    )
    p.add_argument(
        "--tipo-organo",
        choices=list(TIPOS_ORGANO),
        action="append",
        help="tipo de órgano (repeatable)",
    )
    p.add_argument(
        "--start",
        type=int,
        default=1,
        help=f"first result: 1, 1+per_page, 1+2*per_page... (the portal shows at most {MAX_RESULTS})",
    )
    # The portal's own selectors offer only these values; --per-page 15 was rejected as invalid.
    p.add_argument("--per-page", type=int, default=10, choices=(10, 20, 30, 50), help="results per page")
    p.add_argument(
        "--sort",
        default="IN_FECHARESOLUCION:decreasing",
        choices=SORTS,
        help="sort order (default: most recent first; Relevance = the portal's 'Coincidencia')",
    )
    p.add_argument("--delay", type=float, default=0.5, help="seconds to wait after bootstrap")
    p.add_argument(
        "--truncate", type=int, default=0, help="truncate `text` and `resumen` to N chars (0 = no limit)"
    )
    p.add_argument(
        "--ui",
        action="store_true",
        help="force the browser (playwright-cli) for lookups; free-text queries always use it",
    )
    p.add_argument("--fetch", type=_doc_url, metavar="URL", help="download one result document (needs --out)")
    p.add_argument("--out", metavar="DIR", help="directory for the --fetch PDF and its pdftotext output")
    args = p.parse_args(argv)
    if args.fetch and not args.out:
        p.error("--fetch needs --out")
    if not (args.fetch or args.query or args.ecli or args.roj or args.ponente):
        p.error("give a query or at least one of --ecli, --roj, --ponente")
    # The portal page answers this case with a blocking alert() instead of searching.
    if args.desde and args.hasta and (
        datetime.strptime(args.hasta, "%d/%m/%Y") < datetime.strptime(args.desde, "%d/%m/%Y")
    ):
        p.error("--hasta is earlier than --desde")
    if args.start < 1 or args.start > MAX_RESULTS or (args.start - 1) % args.per_page:
        p.error(f"--start must be 1, 1+per_page, 1+2*per_page... and at most {MAX_RESULTS}")

    use_browser = bool(args.ui or args.query or args.fetch)
    if use_browser and not shutil.which("playwright-cli"):
        print(json.dumps({
            "error": "playwright_cli_missing",
            "message": "Free-text queries, --ui and --fetch need playwright-cli on PATH.",
        }))
        return 2
    if args.fetch:
        try:
            result = fetch_document(args.fetch, args.out)
        except Exception as e:
            result = {"error": "fetch_failed", "message": str(e)}
        print(json.dumps(result, ensure_ascii=False))
        return 0 if "error" not in result else 1

    if use_browser:
        search = ui_search
    else:
        s = CendojSession()
        try:
            s.bootstrap()
        except Exception as e:
            print(json.dumps({"error": "bootstrap_failed", "message": str(e)}, ensure_ascii=False))
            return 2
        time.sleep(args.delay)
        search = s.search

    try:
        result = search(
            args.query,
            jurisdiccion=args.jurisdiccion,
            comunidad=args.comunidad,
            fecha_desde=args.desde,
            fecha_hasta=args.hasta,
            roj=args.roj,
            ecli=args.ecli,
            ponente=args.ponente,
            tipo_resolucion=args.tipo_resolucion,
            tipo_organo=args.tipo_organo,
            start=args.start,
            per_page=args.per_page,
            sort=args.sort,
        )
    except Exception as e:
        print(json.dumps({"error": "search_failed", "message": str(e)}, ensure_ascii=False))
        return 2

    if args.truncate and "items" in result:
        for it in result["items"]:
            for key in ("text", "resumen"):
                if it.get(key):
                    it[key] = it[key][: args.truncate]

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
