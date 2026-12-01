# cendoj-search

A small, well-behaved command-line client for the public Spanish
jurisprudence search portal operated by the Consejo General del Poder Judicial
(CGPJ) at [`poderjudicial.es/search`](https://www.poderjudicial.es/search/indexAN.jsp).

The portal exposes no public REST API. Its JavaScript frontend posts the
search form to an internal endpoint when a user clicks **"Buscar"**; this tool
gets that one response and parses it into JSON. Nothing more.

It has two modes with the same arguments and output:

- **Plain HTTP (default).** A stdlib `urllib` client loads the search page,
  then posts the form body. This works for lookups by ECLI or ROJ. It does
  **not** work for free-text queries: the portal rejects them ("búsqueda no es
  válida") unless they come from its own page, even when the body is
  byte-identical to the browser's.
- **Browser.** Opens the search page in a local browser through
  `playwright-cli`, fills the
  form, clicks **"Buscar"**, and parses the response the page receives. This
  is what a person does by hand, one search at a time. It is used
  automatically for any free-text query; `--ui` forces it for a lookup.
  `--start` past the first page clicks the page's own paginator, as a person
  would. The browser session stays open so the documents in the results can be
  fetched from it, and is closed with `playwright-cli close`.

`--fetch <url> --out <dir>` downloads one result document as a PDF through
that browser session and runs `pdftotext` on it when available.

## What it is for

- Looking up individual court decisions (sentencias, autos) by topic, ECLI,
  ROJ, tribunal, jurisdicción, autonomous community, date range, or ponente.
- Personal and educational legal research.
- Driving a single search at a time from a terminal or notebook instead of
  clicking through a web form.

## What it is **not**

- **A crawler.** The script has no pagination loop, no concurrency, no IP
  rotation, and no retry-on-WAF. It is a single-shot client: one page of
  results, or one document, per invocation.
- **An evasion tool.** The portal has a WAF that throttles rapid requests.
  When it triggers, the script reports `{"error": "server_error_or_waf"}`
  and **stops**, in both modes. It does not rotate user agents, spoof TLS
  fingerprints, distribute load, or otherwise attempt to bypass rate limits.
  The browser mode uses the portal's own page as published; it does not forge
  the page's requests from a script.
- **A bulk exporter.** Output is JSON to stdout intended for ad-hoc display,
  with no persistence layer, cache, or batch mode.

## Defensive behavior baked into the script

The client is deliberately conservative:

| Behavior | Why |
|---|---|
| Bootstraps with a real `GET /search/indexAN.jsp` first | Same handshake the portal expects from a browser; no session forgery |
| Single sequential search per invocation | No concurrency, no batching |
| Browser mode submits the real form once and reads its response | Same traffic as a person clicking "Buscar" |
| `--fetch` takes one document URL, no batch mode | Same as a person opening one result |
| Default `--delay 0.5s` between bootstrap and search | Avoids hammering the endpoint |
| At least 5 s between consecutive searches and fetches, across invocations | Back-to-back runs cannot burst the endpoint |
| Stops on WAF response, surfaces error to user | No retry loops, no evasion |
| Standard browser `User-Agent` (Chrome on macOS) | Not impersonating CGPJ infrastructure or another service |
| No persistent cache, no bulk store | Output goes to stdout and disappears |

If you fork this and add aggressive crawling, rotation, or evasion, you are
operating a different tool with a different profile. That is on you.

## Usage

See [`SKILL.md`](./SKILL.md) for full documentation, including filter values
and query strategy for the underlying Autonomy IDOL backend.

Quick examples:

```bash
./cendoj_search.py "responsabilidad patrimonial sanitaria" \
  --jurisdiccion CONTENCIOSO --comunidad MADRID --tipo-organo TSJ \
  --tipo-resolucion SENTENCIA --desde 01/01/2023 --hasta 31/12/2024

./cendoj_search.py --ecli "ECLI:ES:TSJICAN:2024:913"

./cendoj_search.py --fetch "<url from a result>" --out ./docs
```

Offline tests (no network): `python3 -m unittest` from the repository root.

## Disclaimer

The author is not affiliated with the CGPJ, the Centro de Documentación
Judicial, or the Poder Judicial. This software is provided as-is.

## License

MIT — see [`LICENSE`](./LICENSE). Covers this client code only.
