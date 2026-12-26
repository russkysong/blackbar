# Contract regression fixtures

Fixed inputs for `tests/test_regression_contract_redact.py`
(`pytest -m regression`).

| File | Content |
| --- | --- |
| `contract_en_ko.docx` | English source with a Korean draft, 169-row table |
| `contract_ko_en.docx` | Korean source with an English draft, 169-row table |

Both are bilingual translation tables of a public SEC filing: Master
Commercial Services Agreement (Exhibit 10.51), inVentiv Commercial Services,
LLC (Syneos Health) and VBI Vaccines Inc., 2019,
<https://www.sec.gov/Archives/edgar/data/764195/000149315221005171/ex10-51.htm>.

They cover accepted text that also appears inside longer tokens (`EMA`, `PHI`,
`CLIENT`, `WORK ORDER`, `당사자`, `비용`). Do not edit these files; add new
fixtures instead.
