---
name: jurisprudencia-cendoj
description: Search Spanish jurisprudence at CENDOJ (Poder Judicial). Use when user asks for a sentencia, jurisprudencia, STSJ, STS, SAP, ATS, ECLI, or ROJ; wants case law on a legal topic; or filters by sala (Civil/Penal/Contencioso/Social/Militar/Especial), comunidad autónoma, fecha, ponente, recurso. Triggers on "busca una sentencia", "jurisprudencia sobre", "encuentra fallos del TSJ", "qué dice el Supremo sobre", "casos de art X ET", "buscar en CENDOJ".
---

# CENDOJ jurisprudence search

Searches the official Spanish jurisprudence database at `poderjudicial.es/search`. There is **no public REST API**; the portal's JS frontend posts to an internal Struts/IDOL `search.action` endpoint, and the script parses that endpoint's XHTML response into JSON.

The portal only accepts **free-text** searches issued by its own page: a direct POST with a byte-identical body comes back as "*búsqueda no es válida*". So any query with free text runs in a browser automatically, driving the real form via `playwright-cli`. Identifier lookups (`--ecli`, `--roj`) with no free text work over plain HTTP.

## Tooling

`<skill-path>` below is this skill's own base directory, reported when the skill loads. The script sits at its root, so the skill works from whatever location it is installed in — do not hardcode an absolute path.

- `<skill-path>/cendoj_search.py` — pure-stdlib Python script, same arguments and JSON output in both modes:
  - **Browser (automatic for any free-text query)**: fills and submits the portal's own form in the `playwright-cli` browser session, then parses the `search.action` response that the page receives. Needs `playwright-cli` on PATH. `--ui` forces it for a lookup with no free text. See "Browser mode" below.
  - **Plain HTTP (default for lookups)**: bootstraps a session with `urllib` and posts the form body. Used for `--ecli` / `--roj` / `--ponente` lookups without free text.
  - **`--fetch <url> --out <dir>`**: downloads one result document as a PDF through the browser session. See "Document fetch" below.

## When to use it

Trigger on any of these:
- User asks for a sentencia ("busca una sentencia de…", "encuéntrame jurisprudencia sobre…")
- User mentions a tribunal: TS, TSJ, AN, AP, JSO, JCA
- User cites an ECLI or ROJ
- User asks about case law on an article (art. 41 ET, art. 50 ET, art. 1124 CC, etc.)

## Quick usage

```bash
# Free-text search (runs in the browser automatically)
<skill-path>/cendoj_search.py "responsabilidad patrimonial sanitaria"

# Filtered: sala social + Canarias + fechas + sentencias of the TSJ
<skill-path>/cendoj_search.py "despido nulo víctima violencia género" \
  --jurisdiccion SOCIAL --comunidad CANARIAS \
  --tipo-resolucion SENTENCIA --tipo-organo TSJ \
  --desde 01/01/2023 --hasta 31/12/2024 --per-page 20

# Second page of 10 results
<skill-path>/cendoj_search.py "despido nulo" --jurisdiccion SOCIAL --start 11

# Lookup by exact identifier (plain HTTP is enough)
<skill-path>/cendoj_search.py --ecli "ECLI:ES:TSJICAN:2024:913"
<skill-path>/cendoj_search.py --roj "STSJ ICAN 287/2026"

# Truncate `text` and `resumen` for compact output
<skill-path>/cendoj_search.py "..." --truncate 300

# Download one document from a result's `url`
<skill-path>/cendoj_search.py --fetch "<url-from-result>" --out /tmp/cendoj
```

Output is JSON to stdout: `{"total": N, "count": M, "items": [...]}`. `total` is the portal's hit count; only the first 200 can be paged through. Each item has:

| Key | Content |
|---|---|
| `ref`, `db` | portal reference and database |
| `fechares` | resolution date, `YYYYMMDD` |
| `url` | link to the full document (input for `--fetch`) |
| `roj`, `ecli` | identifiers |
| `organo` | heading of the result, e.g. `STSJ Canarias` |
| `ponente`, `n_resolucion`, `n_recurso`, `municipio` | metadata listed under the heading |
| `resumen` | text of the summary block (IDOL's "Resumen Automático", an extract chosen for the query) |
| `text` | the whole result block flattened, labels included |

A field the result does not show is `null`.

## Filter values

| Flag | Allowed values |
|---|---|
| `--jurisdiccion` (repeatable) | `CIVIL`, `PENAL`, `CONTENCIOSO`, `SOCIAL`, `MILITAR`, `ESPECIAL` |
| `--comunidad` | `CANARIAS`, `MADRID`, `CATALUÑA`, `ANDALUCÍA`, `ARAGÓN`, `ASTURIAS`, `BALEARES`, `CANTABRIA`, `CASTILLA_LA_MANCHA`, `CASTILLA_Y_LEÓN`, `CEUTA`, `COMUNIDAD_VALENCIANA`, `EXTREMADURA`, `GALICIA`, `LA_RIOJA`, `MELILLA`, `MURCIA`, `NAVARRA`, `PAÍS_VASCO` |
| `--desde` / `--hasta` | `dd/mm/yyyy` |
| `--per-page` | `10`, `20`, `30`, `50` (the portal rejects other values) |
| `--tipo-resolucion` (repeatable) | `SENTENCIA` (= `SENTENCIA_CASACION` + `SENTENCIA_OTRAS`), `SENTENCIA_CASACION` (casación L.O. 7/2015), `SENTENCIA_OTRAS`, `AUTO` (all autos), `AUTO_ACLARATORIO`, `AUTO_RECURSO` (= `AUTO_ADMISION` + `AUTO_INADMISION`, recurso de casación L.O. 7/2015), `AUTO_ADMISION`, `AUTO_INADMISION`, `AUTO_OTROS`, `ACUERDO` |
| `--tipo-organo` (repeatable) | `TS` (Tribunal Supremo, all salas), `AN` (Audiencia Nacional, all), `TSJ` (Tribunal Superior de Justicia, all salas), `AP` (Audiencia Provincial), `JPI` (Primera Instancia / Sec. Civil), `JPII` (1ª Inst. e Instrucción), `JI` (Instrucción), `JCA` (Contencioso-Administrativo), `JSO` (Social), `JP` (Penal), `JM` (Mercantil), `JVM` (Violencia sobre la Mujer), `JMEN` (Menores), `JVP` (Vigilancia Penitenciaria). Combine with `--jurisdiccion` for one sala |
| `--sort` | `IN_FECHARESOLUCION:decreasing` (default), `IN_FECHARESOLUCION:increasing`, `IN_FECHAENTRADA:numberdecreasing` ("lo más nuevo"), `IP_TIPOORGANO:alphabetical`, `IP_TIPOORGANO:reversealphabetical`, `Relevance` (the portal's "Coincidencia": best match first) |
| `--start` | `1`, `1+per_page`, `1+2*per_page`… up to `200` (the portal shows at most 200 results per query). See "Pagination" below |

A query is optional only when `--ecli`, `--roj` or `--ponente` is given.

## Search strategy — IDOL behavior

The backend is **Autonomy IDOL**. Implications for query phrasing:

- **AND across tokens, not OR**: the free-text box requires EVERY token to appear somewhere in the document. `"derrame café caliente pasajero aeronave quemaduras"` returns **zero** hits, while each of those terms alone matches thousands of documents. Build queries **short and add terms**, never long-and-then-trim — three or four high-signal tokens is usually the ceiling.
- **AND is not relevance**: matching every token only means the words co-occur somewhere in the full text, frequently by accident. `"café aeronave"` returns 179 hits that are almost entirely drug-trafficking judgments, where a coffee and an aircraft turn up in unrelated paragraphs. Query the **legal cause**, not the facts (see step 3).
- **Penal vs Social mix**: queries about "violencia de género" return mostly **penal** results unless you filter `--jurisdiccion SOCIAL`. Always set jurisdicción for labor-law topics.
- **Article numbers tokenize weirdly**: `49.1.m` may not match. Better to combine: legal phrase + tribunal + comunidad. Or use `--ecli` / `--roj` for direct lookup.
- **Synonyms matter**: the law and case law don't always use the user's phrasing. Translate first:
  - "incumplimiento grave" → "despido nulo", "extinción a instancia", "rescisión contrato"
  - "víctima de violencia de género" → "trabajadora víctima de violencia", "ejercicio de derechos sociolaborales"
  - "modificación sustancial" → "art 41 ET", "MSCT", "alteración condiciones laborales"
  - "responsabilidad patrimonial" → "indemnización Administración", "art 32 LRJSP"

## Search loop — query, triage, refine, then respond

This skill operates as a **loop, not a single query**. Spanish judicial decisions contain extensive boilerplate: arts. 55.5 ET, 14 CE, 24 CE, 96 LRJS and similar protective rules are recited routinely in nearly every labour dismissal case, regardless of whether the protected ground is actually at issue. A first-pass search on a generic phrase will almost always include such template matches. **Treating those hits as relevant is the single biggest failure mode of this skill** — it leads to confidently telling the user "*here's a case about X*" when the case merely cites the article protecting X while ruling on something else entirely.

The correct workflow runs **before responding to the user**: search → triage → refine and re-search → (optionally fetch a PDF to confirm) → report. Do not stop at the first result set if the hits look like template. Refine and try again yourself; do not just tell the user to refine.

Budget: at most **2–3 refinement passes** per user request. The WAF starts blocking around 5 rapid requests, so a typical loop is initial + 1–2 refinements + maybe one PDF fetch. Stay inside that envelope.

### Step 1: First pass

Start with **three or four high-signal tokens** plus the obvious filters (jurisdicción, comunidad, fechas). Because the box ANDs its tokens, opening with a long descriptive sentence is the single most reliable way to get zero hits — don't. Goal: gauge total hits and what's actually in the database.

- Zero hits → you almost certainly used too many tokens. Cut to the two or three that carry the legal meaning, then add terms back one at a time.
- Too many penal hits for a labour-law topic → add `--jurisdiccion SOCIAL` (or the matching sala) and retry.
- Many hits but visibly off-topic → the tokens are co-occurring incidentally; switch from fact words to the statutory or doctrinal name of the cause.

### Step 2: Triage — template vs substance

The `text` field is IDOL's auto-extracted résumé. For each candidate hit, ask whether the snippet describes **the case** (hechos, fundamentos, fallo) or merely **names statutes**.

- ❌ Template: *"…el art. 55.5 ET considera nulo el despido de personas trabajadoras víctimas de violencia de género o sexual por el ejercicio de su derecho a la tutela judicial efectiva…"* — recitation of the legal regime. The article was cited; the case is not necessarily about it.
- ✅ Substantive: *"…la actora acreditó su condición de víctima de violencia de género mediante orden de protección de fecha…, y fue despedida tras solicitar la reducción de jornada prevista en el art. 37.8 ET…"* — the protected ground is a fact of the case and the dispute turns on it.

- ❌ Incidental: the query words are all present but scattered across unrelated passages — a drug-trafficking judgment that happens to mention a *café* in one paragraph and an *aeronave* in another. This is distinct from template matching: template noise is boilerplate *law*, incidental noise is boilerplate *narrative*. The tell is a RESUMEN naming a completely different subject matter from the one you asked about.

Substantive engagement appears in hechos probados ("*la trabajadora ostentaba la condición de…*"), in fundamentos jurídicos that analyse the cause *as applied* to this case, or in the case's own headnote (the "RESUMEN" field — distinct from the "Resumen Automático" IDOL extracts). Keywords buried inside a long list of statutory citations are the strongest signal of boilerplate.

If a snippet leaves you genuinely uncertain whether the case is substantive or template — and the case is otherwise a strong candidate — **fetch the PDF** (`url` field, see "Document fetch" below) and read the fundamentos jurídicos. Two minutes of reading is cheaper than misleading the user. Do not, however, fetch PDFs for every hit; use this for the 1–2 borderline candidates that would change your answer.

### Step 3: If hits are weak, refine and re-search yourself

Generic queries ("violencia de género", "despido nulo") match every case that *mentions* the rule. If the triage in step 2 reveals all or most hits are template, **issue a second search yourself** — do not stop and recommend the user run one. The right refinement is to query the **literal phrasing of the article that creates the specific cause of action** the user is asking about:

| Cause | Article | Better query |
|---|---|---|
| Extinción a instancia de la trabajadora víctima | art. 49.1.m ET | `"abandono definitivo puesto trabajo víctima violencia género"` |
| Nulidad del despido por ejercicio de derechos | art. 55.5.b ET | `"despido nulo ejercicio derechos reducción jornada víctima"` |
| Cómputo de ausencias derivadas de violencia | art. 52.d ET | `"ausencias justificadas víctima violencia género no computables"` |
| Reducción / reordenación de jornada | art. 37.8 ET | `"reducción jornada víctima violencia género horario flexible"` |

The table is illustrative, not exhaustive — for any cause of action, the principle is: pick the article that creates the cause, then query phrases that would appear in the *ratio* of a case applying it, not phrases that appear in routine recitations of the protective regime. Article numbers tokenise unreliably in IDOL (`49.1.m` is not one token), so combining a literal statutory phrase with a tribunal/comunidad filter outperforms `"art 49.1.m ET"` alone.

If the user's request doesn't map cleanly to one article, pick the closest cause and run the refined search. You can chain: if refinement on art. 55.5.b still yields template, try art. 49.1.m. Stop after **2–3 refinements** (WAF budget) and report.

### Step 4: Report — including the "nothing relevant found" outcome

After the loop, report honestly. Three outcomes:

1. **Found substantively relevant cases.** List them with ECLI/ROJ, fecha, ponente and one line on what makes them on-point. Note which search yielded them ("*found via refined query on art. 49.1.m ET phrasing*").

2. **Found tangential cases but nothing directly on the cause.** Name them as tangential, do not dress them up. E.g.: "*STSJ X menciona la protección como bloque legal pero el despido se resuelve en otro motivo. No es jurisprudencia sobre la causa solicitada.*"

3. **Nothing relevant after refinement.** **Say so explicitly.** Example:

   > *"Ejecuté 3 búsquedas: inicial `<q1>` (95 hits, todos cita template del art. 55.5 ET), refinada con art. 49.1.m `<q2>` (12 hits, 1 tangencial), refinada con art. 37.8 `<q3>` (0 hits). No he encontrado jurisprudencia del TSJ de Canarias que resuelva sobre la causa solicitada en el rango de fechas indicado. El caso más próximo es STSJ X, pero ruled on Y, no on the gender-violence ground. Posibles siguientes pasos: ampliar a otra comunidad, otro rango, o consultar la Sala Cuarta del TS."*

   A clean "no result found, here is what I tried" is far more useful than a list of impressive-looking citations that don't answer the question. Hiding the absence behind boilerplate matches is the failure mode this loop exists to prevent.

## WAF / rate-limit awareness

> [!warning]
> The portal has an aggressive WAF. After ~5 rapid requests from the same IP it returns HTTP 500 with the page "*Vuelva a probar dentro de unos minutos*". The script reports this as `{"error": "server_error_or_waf"}` in both modes.

Two different refusals, two different fixes:

- `server_error_or_waf` (HTTP 500 / generic error page) is rate limiting. Wait 3–5 minutes before the next search; the browser does not change this.
- `search_rejected` ("*búsqueda no es válida*") on a plain-HTTP search is not a body-format problem: a byte-correct body is still rejected when the portal wants the request from its own page. Rerun with `--ui`. In browser mode it means a filter value the portal refuses.

Keep searches a few seconds apart and stay within the loop budget below.

## Browser mode

- Used automatically whenever a free-text query is given; `--ui` forces it for a lookup without free text.
- Needs `playwright-cli` on PATH; without it the script returns `{"error": "playwright_cli_missing"}`.
- Uses the default `playwright-cli` session: opens one at `indexAN.jsp` if none is open, otherwise navigates the open one back to `indexAN.jsp` (a finished search hides the form). It removes the legal-notice modal itself.
- Leaves the browser open, because "Document fetch" below runs in that session. Run `playwright-cli close` when the research is done.
- Supports every filter flag, including `--start`.

### Pagination

The form's submit always restarts at result 1, so `--start 11` submits the form and then clicks through the page's own paginator to page 2. That is **two searches** against the WAF budget; prefer a larger `--per-page` when you only need more hits. `--start` beyond the last hit (or beyond 200) returns no items without a second request. Read one page at a time as the search loop needs it; never walk every page.

## Document fetch

To read a judgment in full, pass a result's `url` to `--fetch`:

```bash
<skill-path>/cendoj_search.py --fetch "<url-from-result>" --out /tmp/cendoj
# {"pdf": "/tmp/cendoj/<id>.pdf", "bytes": 126507, "text": "/tmp/cendoj/<id>.txt"}
```

- Downloads **one** document per invocation, from the page context of the `playwright-cli` session (opened at the portal first if none is open), because the document endpoint is session-bound: a bare `curl` gets an HTML error page saved under a `.pdf` name.
- Checks the bytes start with `%PDF-`; otherwise returns `{"error": "not_a_pdf", "status": ..., "content_type": ...}` (an HTTP 500 there is the WAF).
- Writes `<id>.pdf` into `--out` and, if `pdftotext` is on PATH, `<id>.txt` next to it (`"text": null` otherwise). The PDF bytes never reach stdout.
- Only accepts `https://www.poderjudicial.es/search/<db>/openDocument/<32 hex>/<yyyymmdd>` URLs. Each fetch counts against the WAF budget like a search.

Then grep the `.txt` for the fact keywords and read the fundamentos jurídicos.

The URL's trailing date is the **optimization date** (when IDOL indexed it), NOT the resolution date — that one is in `fechares`.

## Wire-format gotchas (already handled by the script — for reference)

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

## Legal context

> [!quote] Aviso legal del portal
> "No está permitida la utilización de la base de datos para usos comerciales, ni la descarga masiva de información. La reutilización de esta información para la elaboración de bases de datos o con fines comerciales debe seguir el procedimiento y las condiciones establecidas por el CGPJ a través de su Centro de Documentación Judicial."

- Personal/educational consultation: **OK**.
- Building a derived database / commercial reuse: **needs licence** from CENDOJ (procedure under art. 560.1.10º LOPJ).
- Mass downloading: **prohibited** — and the WAF enforces it technically.

This skill is for **personal queries**, not bulk extraction. Don't loop over thousands of results.
