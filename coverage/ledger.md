# ANTLR grammars-v4 coverage ledger

- Generated: 2026-12-20T02:41:29+00:00
- Upstream: antlr/grammars-v4 @ `7f7aa9e10e45596fd3620718409fc998b3664ec7` (2026-12-18T17:14:08-06:00)
- Pinned grammar files: 755 (sha256 in `coverage/ANTLR-UPSTREAM.json`)

## Totals

| metric | count |
|---|---:|
| units | 556 |
| units with examples | 505 |
| lite matched | 122 |
| compile ok | 552 |
| compile failed | 2 |
| compile unknown | 2 |

## Tier distribution (parser rules)

| tier | parser rules | units |
|---|---|---:|
| A | <= 50 | 347 |
| B | 51-200 | 148 |
| C | 201-500 | 46 |
| D | > 500 | 14 |
| unknown | unknown | 1 |

## Kind distribution

| kind | units |
|---|---:|
| combined | 334 |
| lexer | 2 |
| parser | 220 |

## Lite coverage (semalume/grammars)

| status | units |
|---|---:|
| matched | 122 |
| not matched | 434 |

## Compile status

| status | units |
|---|---:|
| ok | 552 |
| failed | 2 |
| unknown | 2 |

## Top 10 largest units by parser rules

| id | kind | tier | parser_rules | lexer_rules | compile | lite | examples |
|---|---|---|---:|---:|---|---|---:|
| sql_plsql | parser | D | 1238 | 2493 | ok | yes | 190 |
| sql_db2 | parser | D | 1028 | 920 | ok | no | 2 |
| edif300 | combined | D | 832 | 11 | ok | no | 1 |
| sql_cockroachdb | parser | D | 808 | 732 | ok | no | 1 |
| sql_mysql_Oracle | parser | D | 754 | 903 | ok | no | 40 |
| sql_mysql_Oracle_original | parser | D | 754 | 903 | ok | no | 0 |
| verilog_systemverilog_systemverilog | parser | D | 746 | 519 | ok | yes | 120 |
| sql_postgresql | parser | D | 721 | 618 | ok | yes | 214 |
| sql_snowflake | parser | D | 700 | 1000 | ok | no | 55 |
| sql_teradata_teradatasql | parser | D | 646 | 1251 | ok | no | 85 |

## Known gaps

- `_scripts/templates` — not a language (a grammars-v4 tooling template directory); not ported.
- `bcpl_ignore_bcpl` / `bcpl_ignore_bcpl_2` — upstream ANTLR rejects the grammar (`error(119): mutually left-recursive`); PARG likewise refuses indirect left recursion — tracked gap.
- `csharp_v6_CSharp` — case-insensitive id collision with `csharp_v6_csharp` and an action-only preprocessor grammar (every rule is a semantic-action call) — tracked gap.
- Fidelity: the port is a PEG grammar over ANTLR token-stream grammars. PEG ordered choice replaces ANTLR adaptive prediction; semantic predicates, embedded actions, lexer modes and token-level `~` sets are dropped (each flagged per unit in the conversion report); `caseInsensitive = true` is honoured (`%i` folds); `-> skip` / `-> channel(HIDDEN)` become the PARG `skip = trivia` declaration. The ANTLR oracle (tools/antlr/oracle) records the reference accept/reject on the same examples.

