# CENDOJ wire format

Reference for modifying `cendoj_search.py` or calling the endpoint by hand. Not needed to run searches.

The portal's JS frontend posts the search form to an internal Struts/IDOL `search.action` endpoint (`action=query`) and renders the XHTML fragment it returns; the script parses that fragment into JSON. In browser mode the script fills the real form at `indexAN.jsp` (reloading it before each search, because a finished search hides the form, and removing the legal-notice modal), clicks "Buscar", and reads the `action=query` response from `playwright-cli requests`; the page also fires other `search.action` calls (e.g. `queryLastSentences`) that are ignored.

## Body rules

These are the body rules the page itself follows. Getting them right is necessary but not sufficient: for free-text searches a byte-correct body posted from outside the page is still rejected with "*búsqueda no es válida*", which is why free text goes through the browser.

| Quirk | What works | What breaks |
|---|---|---|
| Spaces in body | `+` (form-urlencoded) | `%20` → "búsqueda no es válida" |
| Parens in `VALUESCOMUNIDAD` | `CANARIAS(C)` literal | `CANARIAS%28C%29` → rejected |
| `JURISDICCION` multi-value | `\|SOCIAL\|` (pipe-wrapped) | `SOCIAL` (bare) → no filter applied silently |
| `VALUESCOMUNIDAD` value | `CANARIAS(C) \| ` (with `(C)` + trailing pipe + space) | `ALL@ALL@CANARIAS` (the HTML form `value`) → rejected |
| Sticky session | `JSESSIONID=...sidolapp01..04` (suffix is sticky) | strip suffix → server can't find session, 500 |
| Bootstrap | always `GET /search/indexAN.jsp` first | direct POST without prior GET → 403 |
| `recordsPerPage` | `10`, `20`, `30`, `50` | `15` → "búsqueda no es válida" |
| `SUBTIPORESOLUCION` | leaf values joined by `\|`: `SENTENCIA CASACION\|SENTENCIA OTRAS` | |
| `TIPOORGANOPUB` | each selected option pipe-wrapped: `\|31\|31201202\|33\|34\|` (TSJ) | |
