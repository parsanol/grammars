# Round 16 companion: named reasons for the tracked-gap and precedence-rewrite residue (2026-12-30)

Companion to `2026-12-30-round-16-token-captures.md` (parsanol/parsanol-rs#1171
items 2 and 3). This round implements no new all(*) class (b) predicate and no
precedence rewrite; instead every remaining unit whose ledger decision is
`tracked-gap` (possessive loop/optional or unbounded follow — named engine gap
rs#1078 / rs#1171 item 2) or `precedence-rewrite` (a left-recursive rule with
overlapping alternatives — rs#1171 item 3) now carries an explicit named
reason in `coverage/ledger.json` (`fidelity_gap_explicit`) and
`coverage/ledger.md`: the units, the remaining oracle-only examples, the
failing construct and position, and the mechanism class.

Round 15 already measured and rejected the two cheap levers on these
classes: a caller-follow guard on the anchor alternatives of left-recursive
rules (clu 0/2, mizar 8/10, orc 16/20, plexil 9/11, pluscal 10/11,
esolang_cool 12/20 — all unchanged; the residue is the union-follow
over-approximation and lexer/adaptive loops) and LR-anchor guarding generally
(0 gain). An exact class (b) construct needs a new wire atom (a bounded
backtracking/follow-guard predicate over a possessive loop/optional, or
memoized alternative re-entry under a caller follow class) with cross-runtime
parity and export lowering — not attempted in this round; the residue stays
named per unit.

## tracked-gap (possessive loop/optional or unbounded follow): 18 units

| unit | accepted / checked | oracle-only | first oracle-only example |
|---|---:|---:|---|
| alm | 3 / 5 | 2 | `examples/example2.alm` |
| arden | 2 / 13 | 11 | `examples/Data Interpretation.mlm` |
| cowsel | 8 / 10 | 2 | `examples/assignment_chain.cow` |
| cpl | 10 / 11 | 1 | `examples/test_then_or.cpl` |
| creole | 6 / 7 | 1 | `examples/complete.txt` |
| esolang_whenever | 3 / 5 | 2 | `examples/example1.txt` |
| fantom | 8 / 12 | 4 | `examples/04-loops.fan` |
| gtin | 3 / 20 | 7 | `examples/bookland1.txt` |
| jam | 4 / 6 | 2 | `examples/example1.txt` |
| lcc | 8 / 9 | 1 | `examples/eg3.txt` |
| lean | 17 / 20 | 3 | `examples/example10.txt` |
| memcached_protocol | 0 / 1 | 1 | `examples/example1.txt` |
| mumps | 7 / 11 | 2 | `examples/fibonacci.m` |
| pdn | 1 / 3 | 2 | `examples/example2.txt` |
| python_python2_7_18 | 11 / 20 | 9 | `examples/BaseHTTPServer.py` |
| rfc1035 | 2 / 6 | 1 | `examples/example3.txt` |
| scotty | 0 / 1 | 1 | `examples/example1.txt` |
| vmf | 0 / 1 | 1 | `examples/example1.txt` |

## precedence-rewrite (left-recursive overlapping alternatives): 7 units

| unit | accepted / checked | oracle-only | first oracle-only example |
|---|---:|---:|---|
| alloy | 2 / 3 | 1 | `examples/fs.als` |
| clu | 0 / 2 | 2 | `examples/bottles-133.txt` |
| esolang_cool | 12 / 20 | 8 | `examples/arith.cl` |
| mizar | 8 / 10 | 2 | `examples/quantifiers1.miz` |
| orc | 16 / 20 | 4 | `examples/04-tuples-and-lists.orc` |
| plexil | 9 / 11 | 2 | `examples/nodelist.txt` |
| pluscal | 10 / 11 | 1 | `examples/peterson.txt` |

All 25 units carry `fidelity_gap_explicit` in the ledger after this change
(4 had notes before: arden, rfc1035, scotty, vmf; 21 added here). No ledger
metric changes; the note text is the only delta.
