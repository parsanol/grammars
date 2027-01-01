# ANTLR grammars-v4 -> PARG port tooling

Converts the [antlr/grammars-v4](https://github.com/antlr/grammars-v4)
grammar collection into PARG deep grammars (pinned at
`7f7aa9e10e45596fd3620718409fc998b3664ec7`, 2026-12-18: 556 grammar units
across 422 language groups).

| file | purpose |
|---|---|
| `antlr_to_parg.py` | the converter: reads a `.g4` through the ANTLR4 meta-grammar (`meta/ANTLRv4Parser.g4`, generated Python target) and emits a PARG grammar source + a report |
| `batch.py` | discovers the grammar units in a grammars-v4 checkout (combined / parser+lexer / import families) and converts them into `grammars/<id>.parg` + `report.json` |
| `cst_captures.py` | adds the `--captures semalume-cst` parser-rule captures (`( body ) as <rule>`, non-recursive alternatives for left-recursive rules) to an existing semalume-profile grammar in place — the parse language is unchanged, so a grammar from an older converter generation gains the parser-rule captures without a regenerating re-bake that would regress its acceptance |
| `visible_trivia.py` | turns `skip = trivia` hidden-channel tokens (comments, GraphQL commas, BOM, ...) into explicit visible captures: removes the skip declaration, rewrites `trivia` to use uncaptured raw whitespace copies plus captured visible members, and inserts `[ trivia ]` at every consuming boundary of every parser rule — so comment tokens appear as leaves in the parse tree (Semalume tokenizer/formatter contract) instead of being consumed capture-free by the skip wrapper. Case-insensitive `%i"..."`/`%s"..."` literals are classified as whitespace when pure whitespace, and `__`-prefixed internal helper members stay hidden and unpadded |
| `token_layer_visible_trivia.py` | turns hidden comment tokens of a token-layer grammar (`tokens { ... }`, `-> skip` / `-> channel(...)`) into explicit visible captures: strips the hidden commands, wraps each comment token body as `( body ) as <type>` (mode copies emitting `type(X)` share capture key X), adds a `trivia = 1* ( <types> )` rule and pads every parser rule with `[ trivia ]` at consuming boundaries using the `visible_trivia.py` rewrite (call sites skip the optional before non-left-recursive rules that already absorb leading trivia; `--no-head-pad RULE,...` drops the first head padding for a rule when the token-layer parser mis-handles a lexical-inclusion guard, as for kotlin `postfixUnaryOperation`) |
| `oracle/run_oracle.py` | the ANTLR4 reference harness: runs the real ANTLR 4 tool (4.13.2, Python3 target) on the unit's `examples/` and records accept/reject/token counts (example files are read with `newline=""`, preserving CRLF verbatim as the Java tool does) |
| `run_examples.rb` | runs example inputs through a compiled PARG artifact (accept/reject/timeout); a `SystemStackError` is recorded as `skip` for that example |
| `audit_examples.py` | runs the oracle's example set (plus eligible examples of oracle-unavailable units) through the sealed artifacts and records per-unit accept/reject/timeout, oracle agreement and zero-accept units; raises the runner's Ruby thread stack to 16 MiB (`RUBY_THREAD_VM_STACK_SIZE`) for deep parses |
| `build_corpora.py` | builds `corpora/<id>/corpus.json`, embeds a small `test { ... }` block where possible, and recompiles the artifact (same 16 MiB runner stack); records the byte-identical replay digests (`tree_hash` + `bound_hash`) of every accept case |
| `digests.py` | records and verifies the replay digests of the frozen corpora: `--verify` re-parses every digest-carrying case through the engine and compares; the default bakes them (in-process through the Python runtime, or `--engine-digests FILE` merging the `tools/rust-replay --digests FILE` sidecar) |
| `diagnostics.py` | the converter's unsupported-construct diagnosis: writes `coverage/ANTLR-DIAGNOSTICS.json` + `.md` from the per-unit conversion report (called by `ledger.py`) |
| `ledger.py` | rebuilds `coverage/ledger.json` + `coverage/ANTLR-UPSTREAM.json` + `coverage/ledger.md` + `coverage/ANTLR-DIAGNOSTICS.*`; `--audit` adds the fidelity acceptance fields, totals and gap causes; explicit per-unit `fidelity_gap_explicit` notes explain known remaining gaps |
| `closure.py` | rebuilds `coverage/closure.json` + `coverage/closure.md`: closure of the Semalume lite tier (`lite/manifests/`) against the ledger's `semalume_language` matching — deep languages, tracked gaps and multi-unit (duplicate) languages |

## Unit ids

`<grammars-v4 directory path, '/' -> '_'>` (`java_java`, `sql_postgresql`,
`cpp_cpp14`, ...). The four ids that collide with this repo's own
hand-written flavors (`json`, `csv`, `toml`, `lua`) are suffixed
`_antlr` (the canonical flavors keep their names).

## Conversion rules

- parser rules -> PARG rules (literals, rule refs, groups, `? * +` as the
  PARG prefix repetition forms, optional `[ ... ]`); direct left
  recursion passes through (PARG rewrites it with the ANTLR 4 model; an
  always-true zero-width predicate trails the recursive suffix so the
  nullable? check never mistakes a recursive suffix for a nullable one);
- lexer token rules -> `atomic` PARG rules (skip injection off inside a
  token); `-> skip` / `-> channel(HIDDEN)` rules become the PARG
  `skip = trivia` declaration. Rules declared inside a lexer
  `mode ...;` block are excluded from `skip = trivia`: they are only
  active after a mode switch (not simulated), and folding them into the
  always-on skip lets a catch-all mode token (e.g. Verilog's
  `SOURCE_TEXT`) swallow arbitrary input;
- character sets -> `%x` range alternations (surrogate code points
  stripped: Ruby's Regexp rejects them). Unicode `\p{...}` properties map
  to PARG general categories (`%p{L}`), the named classes (`%c{space}`,
  `%c{alpha}`), or exact PARG expressions for the UAX #31 derived
  properties PARG cannot name (`ID_Start`, `ID_Continue`,
  `Other_ID_Start`, `Other_ID_Continue`) and `Pattern_White_Space` /
  `Pattern_Syntax`; a supported `\P{...}` becomes the class complement
  (`!( X ) any`). Properties PARG cannot express (Grapheme_Cluster_Break,
  EmojiPresentation, Emoji, Extended_Pictographic) are still reported,
  never silently dropped;
- keyword/identifier precedence: ANTLR's implicit literal tokens beat
  identifier rules; identifier-shaped token rules (e.g. `IDENTIFIER`,
  `IDENT`, `ID`, `NAME`) exclude keyword literals with a lookahead
  (`!( ( kw1 / kw2 ... ) !( continuation ) )`, longest keyword first).
  The keyword set includes word-like parser-rule literals, not just
  lexer rules that spell a literal: a parser literal is an implicit
  ANTLR token even when no lexer rule defines it (janus `'PROCEDURE'`
  vs `IDENT`, squeak `'proc'` vs `ID`). A word-like parser literal
  carries the inverse boundary guard (`"namespace" !( continuation )`)
  so it does not match the prefix of a longer identifier
  (`namespaceURI`): ANTLR's implicit literal tokens only win the
  longest match against the identifier rule. The boundary guard is
  emitted only when an identifier token rule can actually match a token
  starting with the literal: gerber `NAME : [._a-z$] [._a-zA-Z0-9]*`
  cannot start with the uppercase token literal `FS` of
  `%FSLAX46Y46*%`, so `FS` carries no boundary guard (round 15 — the
  mode-simulated gerber then accepts 10/10);
- ordered-choice prefix reordering: when a bare rule-reference
  alternative is a proper prefix of a longer alternative (expanded
  through single-branch wrapper rules and single-element heads of
  multi-branch rules: `item : Singleton | range_`,
  `extendedAttribute : NoArgs | ArgList`), the longer alternative is
  emitted first — ANTLR adaptive prediction prefers the longer match.
  The longer branch's extra tail must be able to consume input: when it
  is nullable (`variable` ID vs `function_designator` ID `actuals?`) it
  can match the shorter branch's exact text, so the order is kept.
  Trailing nullable elements of the shorter branch are stripped first
  (`node_stmt : node_id attr_list?`, `node_id : id_ port?` can match
  just `id_`, a prefix of `id_ '=' id_` / edge_stmt — dot), and any
  branch shape (not only a bare rule reference) is compared: a
  nullable leading element expands to its skipped and taken forms
  (`[NEW] atom OPAR? atom? CPAR? AS atom` vs `NEW atom OPAR? atom?
  CPAR?`), and a trailing repetition in the longer branch allows the
  extension (tinyos `atom` vs `name_with_char = atom ('.'? ...)*`;
  pcre conditional `'R' digits?` vs `'R' '&' name`). A lone optional
  extension keeps its order (algol60 `variable` vs `function_designator
  = ID actuals?`). Nested alternations are reordered the same way
  (`('all' | grpnum | linenum)` — focal). Left-recursive rules keep
  their top-level alternative order: PARG's left-recursion rewrite
  relies on the non-recursive alternatives coming first;
- token-literal prefix precedence: a parser choice of references to
  literal-bodied token rules (`compOp : RIGHT_ANGLE_BRACKET |
  GREATER_THAN_OR_EQUALS_OPERATOR`) orders the longer literal first;
  ANTLR's lexer longest match tokenizes `>=` as one token while a PEG
  ordered choice would match the `>` prefix and commit;
- token longest-match precedence: a parser choice of token-rule
  references orders the token that can consume more first — a token
  whose mandatory core extends the other (`INT` `[0-9]+` vs `FLOAT`
  `[0-9]+ '.' [0-9]*`: muparser), whose optional tail is a superset
  (`DECIMAL` vs `FLOAT` `e` exponent: supercollider), a literal-prefixed
  token over a repetition token that can match only a prefix of the
  literal (`HEX_LITERAL` `'0x' hex+` vs `DECIMAL_LITERAL` digits+:
  yara), and a token over a literal it extends (`('$' | STRING_ID)`:
  yara). Equal-language ties keep their order. A literal is NOT a proper
  extension when the other token's own nullable tail reaches the whole
  literal: asm8080 `label : name | register_ | assemblerdirective` —
  `NAME` `[A-Z?@] [A-Z0-9.$?@]*` matches `PC`/`ORG` too, so `REGISTER`
  `'PC'` is not an extension and the declaration order stands; ordering
  `register_` first committed `BPC:` to `B` and rejected the line
  (round 11);
- parser literal vs longer lexer token: ANTLR's implicit literal token
  loses the lexer's longest-match contest to any token rule that matches
  a strictly longer string at the same position (pluscal `":"` vs
  `ASSIGN : ':='`: `x := 1` never produces the implicit `:` token). In
  PARG a parser literal matches raw characters, and the explicit trivia
  padding between sequence elements lets `label ":"` match `x ` + the
  `:` of `:=`. A parser literal that is a proper prefix of a default-mode
  token rule is guarded with a negative lookahead on the token's residual
  after the literal (`":" !( "=" )`; ixml `"*" !( "*" )` vs `DSTAR '**'`,
  llvm-ir `"!" !( ( EscapeName / Id ) )`). The fresh guard-lowered
  pluscal emission goes back to 10/11 from the 2/11 the trivia padding
  regression produced (round 15);
- parser-literal token precedence: ANTLR implicit literal tokens win
  equal-length ties against lexer token rules, so a single-char or
  repetition token rule excludes parser literals at the tie unless the
  rule can match longer (`CHAR` guards `!( "@" )`; `PRINTABLECHARACTER`
  and identifier token rules guard `!( ( "$." / ... ) !( continuation
  ) )`; non-word parser literals join the identifier keyword set, e.g.
  asmRISCV NAME vs `.align`). Tokens referenced inside another lexer
  rule (inlined token regex) only keep the word-literal exclusion;
- default-mode wildcard token precedence: a default-mode single-char
  catch-all (`OTHER : .`, `TEXT : .`) matches only where no earlier
  default-mode token rule matches and no later rule matches two or more
  characters, so it is guarded with a negative lookahead on the
  competing default-mode rules (`OTHER = !( ( ... ) ) any`; tinyos_nesc
  `symbol : OTHER` no longer swallows `{`/`}` that OBRACE/CBRACE win).
  The guard is exact because the wildcard matches one character; pcre
  and velocity keep their accepts once the ordered-choice fixes below
  apply;
- greedy lexer tail longest match: a greedy repetition followed by a
  non-nullable item whose first characters overlap the repetition body
  matches up to the LAST such item, since ANTLR's lexer regex is
  longest-match and backtracking while PEG's repetition is possessive.
  `A* Y` becomes `A*? !( A+? Y ) Y` (turtle/prov-n `PN_PREFIX
  ((PN_CHARS | '.')* PN_CHARS)?`, bibtex `LBRACE (ESC | B)* RBRACE`).
  The guard sits BEFORE the trailing item and demands one more body step:
  an earlier `A*? Y !( A*? Y )` asked whether another `A* Y` follows the
  token, which vetoed a legitimate match whenever the rest of the file
  held one more reachable `Y` — asm8080 `STRING : ''' ('''' |
  ~''')* '''` rejected every string of a file that quotes twice,
  because its body cannot step over the closing quote to reach the later
  one (ANTLR's longest match stops at the first unreachable one too; the
  guard is now the same question from the other side) (round 11). The
  greedy-plus form `A+ Y` becomes `A A*? !( A+? Y ) Y` (`A+ Y` =
  `A A* Y`; tcpdump `DESTINATION : ~[ \t\r\n<>]+ ':'` must end the token
  at the last `:`, ruleworks `TOK_VARIABLE : '<' NONMAGIC+ '>'`) (round
  15);
- nested sequences inside alternatives, optionals and repetition bodies
  are flattened so PARG's skip injection reaches every token
  (`inheritance : ':' ID | /* empty */` still skips the space after the
  colon; janus `('PROCEDURE' IDENT statements)*` recovers the space
  before `IDENT` behind a nested sequence plus lookahead). A terminal
  exposed to the injected skip is protected by the trivia precedence
  guard below. PARG's automatic skip does not reach a literal terminal
  inside an optional/repetition body or an alternative inside a
  repetition body, so those get an explicit `[ trivia ]` prefix
  (prov-n `(',' '[' attributeValuePairs ']')?`, yara
  `string_id_list`);
- skip trivia precedence: ANTLR's lexer picks the longest match and
  breaks ties by rule order, so a skip / hidden-channel rule only fires
  when it wins that contest. A single-character trivia member
  (`WS : [ \t\r\n]`, catch-all `WS : . -> skip`, `ERRCHAR : .
  -> channel(HIDDEN)`) is guarded with a negative lookahead on every
  earlier token rule whose first-character set overlaps
  (`trivia = 1*( ( !( EOL ) WS ) )`): for a single-character member any
  earlier rule that matches at all wins (longer match or rule-order
  tie). Nullable earlier rules are never guarded (a negative lookahead
  over a nullable rule cannot succeed). Multi-character skip rules
  (comments against `/`) win the longest match and are left unguarded;
- ordered-choice nullable star lowering: an alternative `X*` with a
  non-nullable `X` in a choice with other branches becomes the optional
  of a plus alternative `[ X+ / ... ]`, keeping branch order: ANTLR can
  take the star's zero-iteration case when another branch is needed
  (stellaris `group : '{' (expr* | id_) '}'`), while a PEG star always
  succeeds and commits the choice;
- optional backtracking: `[ X ] rest` expands to `( X rest / rest )`
  when a later element (behind nullable elements only) is the same
  non-nullable rule reference `X`: PEG's optional is possessive, while
  ANTLR backtracks across the alternative (tinyos
  `componentDeclaration? ... componentDeclaration`, mckeeman
  `HexCode : ... | Hex? Hex Hex Hex Hex`). The alternative is the union
  of the optional's two cases, so the accepted language is unchanged;
- lazy repetition spine: a parser rule whose whole body is a lazy
  repetition (`desc : .*? ;`) keeps the bare repetition as its body;
  PARG's continuation-aware lazy repetition resolves the rule reference
  on the spine (`lazy_spine` walks `Entity`/`Named` wrappers), and a
  leading `[ trivia ]` sequence wrapper hides it (xyz `desc` followed
  by EOL at the caller);
- `EOF` -> `[ trivia ] !( %x00-D7FF / %xE000-10FFFF )` in parser rules
  (the trivia ref is the PARG trailing-skip hook), `!( ... )` in lexer
  rules;
- start-rule prefix semantics: ANTLR's start-rule call matches a prefix
  (trailing tokens after the first parser rule are ignored; a nullable
  first rule accepts any input), while PARG's entry parse consumes the
  whole input. The converter wraps the entry rule with a trailing
  any-star (`__antlr_start = <entry> * ( any )`) so a prefix match
  accepts like ANTLR (algol60's nullable `empty_` entry, the
  unicode_graphemes `emoji_sequence` prefix);
- Unicode charset properties PARG cannot name (Grapheme_Cluster_Break,
  EmojiPresentation, Emoji, Extended_Pictographic) are baked as exact
  code-point range tables (`tools/antlr/unicode_grapheme_props.py`,
  generated from the Unicode data in CPython `regex` 2026.2.28 /
  Unicode 17) and emitted as `%x` class alternations; a `\P{...}` form
  is the class complement;
- mode-scoped token precedence: ANTLR's lexer resolves the rules of the
  active mode by longest match, ties broken by declaration order. A
  mode-scoped single-character token rule (catch-all `Any`, the
  non-greedy `.+?`, single-character punctuation) is guarded with a
  negative lookahead on the same-mode rules that win that contest —
  every earlier rule of the mode, and later rules whose minimum match
  length is at least two (swift-fin `V_VALUE : Any;` vs the earlier
  `V_END : '}' -> popMode;`, arden `TEXT : .+?;` vs the later longer
  `ADSC : ';;'`). Default-mode rules are left unguarded: their
  char-level `any` fallback carries vacuous accepts several grammars
  agree on (pcre, velocity);
- lexer mode simulation (grammars#6): lexer modes are lowered into a
  per-parse PARG state slot (`state __antlr_mode: string`) when the mode
  machine is sound — flat `mode()` transitions, or `pushMode`/`popMode`
  where the popped mode has exactly one push parent and no other entry
  (mermaid's `CLASS_BODY` pushed from `CLASS_MODE`, ixml's `HEX_MODE`,
  basic's `IMAGE_MODE`), commands uniform across a rule's alternatives,
  and no `-> more` (which concatenates token text and has no state-op
  lowering). Each parser-referenced token type becomes a `switch
  __antlr_mode { "MODE" -> <helper> ... }` dispatcher over its mode
  producers (a rule's own name or a `type()` alias), each producer helper
  matches the raw token body and then `set __antlr_mode = "<target>"`,
  and a `popMode` helper writes the deterministic parent mode. There is
  no default arm: a token type absent from the active mode fails like
  ANTLR. `skip = trivia` dispatches on the same slot (`trivia = 1*(
  switch __antlr_mode { ... } )`), so mode-scoped hidden rules only fire
  in their mode and a default-mode whitespace rule no longer eats a
  mode's newline token (mermaid `ER_NL`). The entry wrapper is atomic
  and initialises the slot before any token:
  `atomic __antlr_start = ( set __antlr_mode = "DEFAULT_MODE" ) <entry> * ( any )`.
  The per-unit report records `modes_simulated`; units whose mode
  machine needs a stack (a `popMode` mode with several push parents) or
  `more` stay on the old behaviour (verilog_verilog_*, etc.);
- nested-repetition trivia padding and guard pruning: PARG's skip
  injection does not descend into a repetition nested in a repetition
  body, so sequences inside repetition bodies get explicit optional
  trivia prefixes (mermaid `ER_KEY (ER_COMMA ER_KEY)*` spacing; yara
  meta/strings). A possessive-repetition guard `!(next)` is omitted when
  the repetition body's and `next`'s exact first-character sets are
  disjoint (the repetition already stops there; no lookahead) —
  `GuardLoopsTest`; this also keeps state-mutating token dispatchers out
  of lookahead, where a memoized StateSwitch replay would skip the slot
  write;
- token-reference keyword boundary: a parser reference to a
  literal-bodied word token rule (`ER_STRINGTYPE : 'string'`) carries the
  same identifier-continuation boundary guard as a parser word literal
  (`!( ident-continuation )`), so ANTLR's longest match gives `string[]`
  to the identifier token rule instead of the keyword prefix (mermaid
  keys example);
- optional-prefix token longest match: a token with a leading optional
  element can match a prefix of a longer literal-prefixed token, so the
  longest-match comparison also considers the optional's skipped form:
  `DECIMAL : '-'? DIGIT+` vs `HEX : '0x' ...` / `BINARY : '0b' ...`
  (chip8octo `num_`), `INTEGER_LITERAL` with its optional brace/quote
  prefix vs bibtex `STRING_LITERAL`. Without the skipped form the core
  `DIGIT+` is never compared with the literal head;
- overlapping optional backtrack: PEG's optional is possessive, so
  `[ X ] rest` expands to `( X rest / rest )` not only when `rest`
  repeats the same rule reference but whenever FIRST(X) overlaps
  FIRST(rest): snobol `line : label? subject ...` (`label = STRING`,
  `subject = AMP? STRING`) commits to the optional and then fails on
  subject, while ANTLR predicts the alternative without it (grammars#9
  round 10);
- adaptive-loop viability guard: ANTLR's adaptive loop prediction
  refuses an iteration that no viable continuation can follow (abnf
  `concatenation : repetition+` stops before the next rule's identifier
  because a concatenation is followed by `/` or the next `rule_`, never
  by `=`). PEG's repetition is possessive, so a trailing repetition
  whose body's first characters overlap its follow gets the and-predicate
  "another iteration or a follow can start":
  `*( E !( !( [ trivia ] ( FIRST(E) / FOLLOW ) ) ) )` (PEG writes
  `&X` as `!( !( X ) )`). FOLLOW is the union over every caller context
  (sound: it never refuses a viable iteration), computed over the rule
  graph including nullable rules and loop bodies (a ref in a loop body
  may be followed by the body again or by the loop's tail); the guard is
  skipped when it is vacuous (FIRST and FOLLOW already cover every valid
  code point, `desc : .*` before EOL) or the loop is lazy;
- caller-context lookahead for the ordered-choice class (grammars#61):
  ANTLR resolves a parser rule's alternatives by ALL(*) adaptive
  prediction — the alternative is the one viable in the CALLER context
  (round 11's datum: asm8080 `argument`; scotty `digits` must stop before
  the caller's next prefix_exp).  An ambiguous parser rule (>= 2
  alternatives whose first-character sets overlap, not left-recursive)
  guards every alternative with the caller follow as a one-character
  lookahead predicate and keeps the unguarded alternatives as the
  fallback: `R = A1 &F / A2 &F / ... / A1 / A2 / ...` with
  `&F = !( !( [ trivia ] ( FOLLOW_CLASS / EOF ) ) )` and FOLLOW_CLASS
  the union over every caller context of the first characters that can
  follow the rule (the same follow walk the viability guard uses).
  The guard can only reject an alternative whose next character no
  context can continue after; the unguarded fallback restores the plain
  ordered choice whenever every guarded alternative was rejected
  (including end of input: EOF is in the class, so an alternative that
  runs to the end keeps working).  Left-recursive rules are never
  guarded — PARG's left-recursion rewrite relies on their alternative
  order and the decision is precedence, not follow (the ledger's
  `adaptive-prediction` / `precedence-rewrite` gap).  A per-context
  copy of the rule (`R__lk = A1 &F_ctx / ... / R`, one per distinct
  caller follow) was measured and rejected: the contexts multiply
  through recursion and nullable chains (37 copies for scotty's 9
  rules) for no discrimination the follow class does not already give.
  Without the EOF arm in the class the guard flips scotty but regresses
  cpl and xpath_xpath1: the union class cannot tell a legitimate
  end-of-input follow from an illegal one, so EOF stays in.  The guard
  distributes over a nested alternation branch (an optional-backtracking
  expansion `( X rest / rest )`): each sub-branch carries its own guard
  so the earlier sub-branch's failed guard falls through to the next
  (asm8080 `line : lbl? (instruction | ...)` in the token-layer
  emission, which does not wrap a branch in `[ trivia ]`; reported as
  `caller_lookahead.distributed_branches`);
- continuation-viability guard (rs#1210): the exact continuation the
  parse context provides, as the engine's `~` predicate (the wire atom
  `Atom::Viable`, parsanol-rs#1210).  Zero-width and value-less, `~`
  succeeds iff the active continuation — the pending tail of every
  enclosing sequence and repetition up to the root — can complete the
  parse from the current position; unlike the static follow class
  above, the engine evaluates it over the actual context (the caller's
  pending elements, the enclosing loop's exit or next iteration).  It
  is attached (a) after a greedy repetition body or an optional body
  whose first characters overlap its follow (the follow is the local
  tail plus the rule's union follow), (b) after each branch of an
  ambiguous nested ordered choice (`( A | B ) rest`), and (c) after each
  alternative of an ambiguous rule-level choice, with the unguarded
  branches kept as the fallback so the accepted language is unchanged.
  Alternatives of a mutually recursive rule (an SCC of two or more
  rules, e.g. creole's 22-way `markup`) are not guarded: the probe
  would backtrack through the cycle, and the loop/optional guards carry
  the decisions there (a directly self-recursive rule such as scotty's
  `digits` keeps them).  Negative lookahead bodies are left unguarded
  (a body that succeeds fails the enclosing match, so there is no
  continuation to probe from inside it).  Grammars with lazy
  repetitions (the lazy-spine sequence path keeps no continuation
  frames) and the token-layer / semalume capture profiles keep the old
  lowering.  Reported as `viable_guard` in the per-unit conversion
  report (`rules`, `alternatives`, `loops`, `optionals`,
  `mutual_skipped`, `skipped`); `PARG_VIABLE=0` disables the pass.  A
  grammar carrying `~` embeds no `test { ... }` block: the Ruby
  compiler's embedded test runner interprets with the pure-Ruby engine,
  which declines the predicate (`Parsanol::Atoms::Viable#try` raises
  `NotImplementedError`: parse with `mode: :native`), so `parsanol parg
  test` compiles and lints the grammar and the corpus replay gates
  exercise the artifact (the same rule as the token layer, below);
- greedy loop normal form (round 13): `(Y R)* Y` / `(Y R)+ Y` is
  re-anchored to `Y (R Y)*` / `Y (R Y)+` when Y is non-nullable and the
  repetition body is a sequence of at least two elements starting with
  the very expression that follows the repetition.  ANTLR's adaptive
  loop refuses an iteration that leaves no viable continuation, while
  PEG's repetition is possessive: asm8080 `prog : EOL* ((line EOL+)*
  line EOL*)? EOF` consumes the last line plus its EOL and then fails
  on the required `line` at end of input (`(line EOL+)* line` and
  `line (EOL+ line)*` generate the same sequences of lines and EOLs; a
  failed `R Y` iteration rolls back its R match and leaves the final Y
  to the follow).  Reported as `greedy_loop_normal_form`;
- labels (`x=rule`), alt labels (`#label`) and element options are
  dropped (ANTLR labels are not tree nodes);
- semantic predicates, embedded actions, lexer modes the state slot
  cannot express (stacked `pushMode`/`popMode`, `more`), token-level `~`
  sets and rule arguments are recorded in the per-unit report, never
  silently dropped. A multi-element token-level `~` set is the complement
  of the union: every excluded element gets its own negative lookahead
  before any char (`!( A ) !( B ) ... ( any )`); a single-element set
  keeps the older `( !( A ) any )` form.

## Capture profile (Semalume)

PARG edition 2's implicit `Named` wrap only names rules whose body
produces no capture (leaf-most rules), so the default conversion leaves
token rules and parser rules with inner captures uncaptured
(`Semalume::PargSource.capture_names` misses e.g. `STRING`, `NUMBER`,
`WS` in `json_antlr` or `ID`, `WS` in `abnf`). The converter's opt-in
capture profile emits explicit captures (`--captures`; the default
`none` keeps the classic output byte-identical):

- `semalume` — every non-fragment lexer token rule body gets
  `( ... ) as <RULE_NAME>` (fragments/helpers stay uncaptured: PARG's
  `captured_reachable?` leaves them unwrapped); every parser-rule string
  literal is rewritten to a reference to the lexer token rule whose
  whole body is that literal (exact match, case-folded when the grammar
  declares `caseInsensitive`), or to a synthetic `atomic` token rule for
  the literal when no such rule exists. Synthetic token names are
  lowercase and deterministic: word-like literals become
  `keyword_<text>`, punctuation composes single-character names
  (`lbrace`, `rbrace`, `colon`, `comma`, `lbracket`, `lparen`, `equals`,
  `slash`, `star`, `minus_gt`, ...), others fall back to
  `lit_<codepoints>`; a collision with a grammar rule gets a `_2`, `_3`
  suffix. The generated file carries `# parg-lint: allow duplicate-captures`
  (a token rule referenced twice in one sequence is ordinary structure —
  the same opt-out the hand-written flavor grammars use).
- `semalume-cst` — `semalume` plus an explicit capture on every parser
  rule (`( body ) as <rule_name>`) for Semalume path selectors. A
  left-recursive rule cannot wrap its whole body (PARG rejects a capture
  around the recursive alternative), so its non-recursive branches are
  captured instead.

```sh
# converter CLI
python3 tools/antlr/antlr_to_parg.py --file X.g4 --out X.parg --captures semalume
# batch
python3 tools/antlr/batch.py --gv4 /path/to/grammars-v4 --out-dir /tmp/out/grammars \
  --captures semalume
```

Entry selection: the entry rule defaults to the main grammar file's first
parser rule, which is a sub-rule in five priority units (semalume/grammars#209
`deep-grammar-entry-mismatch`): python3 (`single_input` -> `file_input`),
dart2 (`additiveExpression` -> `compilationUnit`), scala3
(`colonBraceBlockOpen` -> `compilationUnit`), typescript (`initializer` ->
`program`) and vhdl (`abstract_literal` -> `design_file`). `batch.py` maps
those unit ids to their whole-document rule in `DOCUMENT_ENTRIES`; `--entry
NAME` (both CLIs) overrides the table for one run.

Pilot results (compiled with parsanol 1.8.18.3; `capture_names("main")`
before -> after with `semalume`):

- `json_antlr`: `[EXP, HEX, INT, SAFECODEPOINT]` (4) ->
  `[NUMBER, STRING, WS, colon, comma, keyword_false, keyword_null,
  keyword_true, lbrace, lbracket, rbrace, rbracket]` (12);
- `abnf`: `[BIT, COMMENT, DIGIT, HEX_DIGIT, INT, LETTER, ProseValue,
  STRING]` (8) -> `[COMMENT, ID, INT, NumberValue, ProseValue, STRING,
  WS, equals, lbracket, lparen, rbracket, rparen, slash, star]` (14);
- `python_python3`: 19 fragment captures -> 101 token captures (including
  `DEF`, `CLASS`, `IF`, `STRING`, `NUMBER`, `NAME`, `NEWLINE` and the
  operator tokens; parser literals map to the existing lexer keyword /
  operator rules), and 215 with `semalume-cst` (adds the parser rule
  names such as `funcdef`, `classdef`, `pair`). (The current default
  converter output for this unit hits a pre-existing `guard_loops`
  self-reference compile error on 1.8.18.3 — the committed grammar
  predates that converter change; dropping that one `!( expr )` guard
  compiles and does not affect the capture names.)

The canonical deep grammar set — the 133 distinct units Semalume's
`parsanol-grammars.json` maps as `deep` — carries the profile: 106
ANTLR units re-baked under `--captures semalume`, the four pilot units
(golang, java_java, javascript_javascript, lua_antlr) and the
hand-written flavor grammars that already capture their tokens (json,
adoc, ladl, mf2, fluent, parg, pfs, smls). The remaining deep units
stay on the classic profile until a later re-bake: the three
converter-dropped units (basic_fullbasic, verilog_verilog_verilog,
yara), the two hand-written flavors without token captures (ini, toml)
and ten ANTLR units whose converter output (classic profile identical)
regresses acceptance (css3, glsl_glsl, koka, less, objc, ruby, xml,
csharp_v15, javascript_jsx, protobuf_protobuf3).

The token-layer emission carries the semalume token captures inside the
`tokens { ... }` rule bodies (`NAME = ( body ) as NAME`, rs#1171): the
engine evaluates the body at lex time and the parser's `Token` atom
returns the captured value tree, so the artifact's `capture_names` lists
the tokens and the parse tree binds them like classic captures. (On
engine 1.8.36 and earlier the lexer discarded those captures, so the
semalume-profile units were measured with the token layer but not
re-baked under it; the round-16 re-bake follows the engine release.)

## Token-layer emission (grammars#6 / parsanol-rs#1105)

The engine's additive lexer token layer (`tokens { ... }`: named token
rules per mode, longest match, `skip`/channels, `type`, `more`, the mode
stack, `EOF`) ships in engine 1.8.28. The converter emits it under
`PARG_TOKEN_LAYER=1` (or `Emitter(..., token_layer=True)` /
`batch.py --token-layer`); the default conversion is byte-identical.

- **Tokens block.** Every non-fragment lexer rule becomes a named token
  rule in the `tokens { ... }` block, in declaration order (default-mode
  rules first, then `mode M { ... }` blocks in ANTLR mode order), with
  its lexer commands: `skip`, `more`, `popMode`, `mode(M)`,
  `pushMode(M)`, `type(T)`, `channel(C)`, in ANTLR order
  (`-> channel(COMMENTS), type(BLOCK_COMMENT)`).
- **Parser literals.** A parser literal is an implicit ANTLR token: it
  is rewritten to a reference to the lexer token rule that spells it, or
  to a synthetic literal token rule (`keyword_*` / punctuation names /
  `lit_*`) when no rule defines it. Synthetic rules are emitted first:
  ANTLR's implicit literal tokens win equal-length ties against the
  grammar's token rules.
- **Fragments** are not tokens (every rule in the block is a
  longest-match candidate): a fragment is expanded into the rules that
  reference it. A recursive fragment is unfolded `recursive_fragment_depth`
  (2) levels — nested constructs such as verilog's balanced-parentheses
  `MACRO_ARGS` tokenize to that depth — and the self-reference is
  dropped beyond it; reported (`recursive_fragments_approximated`,
  `recursive_fragment_depth`; verilog `MACRO_ARGS`).
- **Parser rules** stay as emitted, except that the guard-simulated
  lexical lowering is gone: no `skip = trivia` / `[ trivia ]`, no
  token-longest-match reorder, no lexer-mode state slot, and `EOF`
  renders as the reserved `EOF` token type (also inside the
  caller-context lookahead class: `( class / EOF )`). The parser-side
  lowerings (caller-context lookahead, optional backtrack, prefix
  reorder, left recursion) are unchanged.
- **Commands per alternative.** ANTLR attaches commands to each
  alternative; the token layer attaches one list per token rule. A rule
  whose alternatives carry different commands is reported
  (`mixed_command_rules`) and emitted without commands (none of the
  measured units has one).

Compiling the emission needs a PARG frontend that parses the `tokens`
block: the Rust frontend (engine >= 1.8.28; e.g. the `parsanol` npm
`compileSource`) and, from parsanol 1.8.33.1, the Ruby PARG compiler
(parsanol-ruby#800). The registry's grammar gate tests the guard-lowered
grammars with parsanol 1.8.18.3 and the token-layer grammars with
1.8.33.1 (`.github/workflows/parg-conformance.yml`): the 1.8.33.1
compiler is pathologically slow on the large semalume grammars
(sql_plsql's compile alone exceeded 23 min CPU vs 1m15s under 1.8.18.3,
sql_tsql exceeded 120 s), so each grammar stays on the train it was
baked with. The Ruby compiler's embedded test runner still interprets
the grammar with the pure Ruby engine, which does not implement the
token layer yet (`Parsanol::Atoms::Tokens#try` raises
`NotImplementedError`: parse with `mode: :native`), so token-layer
grammars carry no `test { ... }` blocks — `parsanol parg test` compiles
and lints them, and the corpus replay gates exercise the artifact. The
token-layer emission carries the `semalume` token captures inside the
`tokens { ... }` rule bodies (rs#1171; see above): `( body ) as NAME`
wraps every non-fragment token rule, the engine binds the capture on the
parser's `Token` atom, and the artifact's `capture_names` lists the
tokens. The `semalume-cst` parser-rule captures are not emitted on a
token-layer grammar.

Bound and measurement (2026-12-29, `benchmarks/antlr-port/results/
2026-12-29-token-layer.md`, coverage ledger `### Token layer`): of the
150 gap units, 87 are the `token-layer` decision class (an overlapping
token-reference choice) and 61 use lexer commands beyond `-> skip`
(union 112, an upper bound for the lexical share). Measured with the
token layer: verilog_verilog_verilog and verilog_verilog_verilogpre
0/11 -> 1/11 accepted (agreement 10 -> 11; `unicode_macros.v` through
the mode stack + `more`), asm_ptx_ptx-isa-1.0 0/1 -> 1/1 (agreement
0 -> 1; `PARAM_VAR_NAME` beats `IDENTIFIER` by longest match), bibtex
0/1 -> 1/1, basic_fullbasic 16/20 -> 19/20.
Round 13 (2026-12-29, `benchmarks/antlr-port/results/
2026-12-29-fidelity-round-13.md`): with the greedy loop normal form the
parser-level residue closes — asm8080's token layer accepts 11/20
(agreement 9 -> 20, oracle-only 11 -> 0): the greedy-loop rewrite alone
gives 8/20, the guard distribution adds the other three (CPM22.ASM,
AS4SEAR.ASM, COPYSYS.ASM); the five other token-layer units keep their
results.  Cost: rejected inputs pay the full-input lex (24x-34x slower
than the guard form's early failure); on basic_fullbasic's shared
accepted inputs the token layer is 16.5x faster (17.0 vs 280.6 us/B)
because the guard and state-slot machinery cost more than the lex +
plain parse.
Round 14 (2026-12-30, `benchmarks/antlr-port/results/
2026-12-30-token-layer-rebake-r14.md`): with the Ruby compiler 1.8.33.1
the five named token-layer units are re-baked (grammar + artifact +
corpora, no embedded test blocks) — asm_asm8080 0/20 -> 11/20 accepted
(agreement 9 -> 20, oracle-only 11 -> 0), asm_ptx_ptx-isa-1.0 0/1 ->
1/1 (agreement 0 -> 1), verilog_verilog_verilog and
verilog_verilog_verilogpre 0/11 -> 1/11 (agreement 10 -> 11),
basic_fullbasic 16/20 -> 19/20 (agreement 16 -> 19, oracle-only 4 -> 1).
Every classic-profile token-layer-bound gap unit (112 units, 456
oracle-only examples) was then measured with the same converter and
compiler: 55 improved (+182 accepted / +182 agreement) and are re-baked
with the token layer (31 gap units cleared), 5 regressed and stay
guard-lowered (cowsel, cql3, fdo91, koka, plm), 52 are unchanged.
bibtex's token layer accepts examples/references.bib (0/1 -> 1/1) but
stays on its committed semalume artifact (captures preserved). The
ledger moves agreement 2893 -> 3092, oracle-only 611 -> 412, token-layer
gap units 148 -> 113, union bound 111 -> 87.
Round 15 (2026-12-30, `benchmarks/antlr-port/results/
2026-12-30-fidelity-round-15.md`): converter fixes close two gap units
and lift a third — the greedy-plus lexer tail longest-match rewrite
(`A+ Y` -> `A A*? !( A+? Y ) Y`) re-bakes tcpdump 1/10 -> 10/10
accepted (agreement 1 -> 10, oracle-only 9 -> 0, cleared), the
identifier boundary guard now fires only when an identifier token rule
can match the literal, plus the mode `type(X)` alias placeholder fix,
re-bake gerber 8/10 -> 10/10 (agreement 8 -> 10, oracle-only 2 -> 0,
cleared), and the plus rewrite re-bakes ruleworks 0/3 -> 2/3 accepted
(agreement 0 -> 2, oracle-only 3 -> 1, adaptive-prediction ->
adaptive-prediction-partial: count.rul and tourney.rul accept,
advent.rul stays a false reject and rejects slowly, ~6 s Ruby / ~2.3 s
native). A parser literal that is a proper prefix of a longer
default-mode token rule carries a residual lookahead (`":" !( "=" )`),
which returns the fresh guard-lowered pluscal emission to 10/11 (the
trivia padding had regressed it to 2/11). The other 18 changed
classic-profile gap units measure flat. Of the 25 committed token-layer
gap units, 23 have identical emission under the round-15 converter and
the 2 changed ones keep their committed artifacts: sql_snowflake
16 -> 15 accepted (4 timeouts under the 8 s runner budget) and
sql_teradata_teradatasql flat 18/20 (1 timeout). Agreement
3092 -> 3105, mismatches 418 -> 405 (oracle-only 412 -> 399), gap units
113 -> 111 (converter-dropped-partial 11 -> 10, adaptive-prediction
15 -> 14).

## Usage

```sh
# convert every unit (one output per grammars-v4 grammar unit)
python3 tools/antlr/batch.py --gv4 /path/to/grammars-v4 --out-dir /tmp/out/grammars --report /tmp/out/report.json
# reference oracle
python3 tools/antlr/oracle/run_oracle.py --gv4 /path/to/grammars-v4 --out /tmp/oracle.json
# corpus + in-file tests (compiled artifacts in --artifacts)
python3 tools/antlr/build_corpora.py --gv4 /path/to/grammars-v4 \
  --grammars /tmp/out/grammars --artifacts /tmp/out/artifacts --corpora /tmp/out/corpora \
  --oracle /tmp/oracle.json
# PARG acceptance over the oracle examples (sealed artifacts)
python3 tools/antlr/audit_examples.py --gv4 /path/to/grammars-v4 \
  --oracle /tmp/oracle.json --grammars grammars --artifacts artifacts \
  --out /tmp/audit.json
# ledger (with fidelity acceptance fields when --audit is given)
python3 tools/antlr/ledger.py --gv4 /path/to/grammars-v4 \
  --report /tmp/out/report.json --audit /tmp/audit.json
# lite-tier closure (reads coverage/ledger.json + lite/manifests/)
python3 tools/antlr/closure.py
```

## Replay digests (byte-identical 4-runtime replay)

A corpus case carries `input` + `kind`, and every accept case carries two
digests the native engine computes:

| field | what it is |
|---|---|
| `tree_hash` | canonical (RFC 8785) sha256 of the entry's parse tree — the engine's `parse_shape` wire |
| `bound_hash` | canonical sha256 of the entry's bound output — the `apply_bindings` map every consumer reads (`{}` when the artifact has no bindings) |

Top-level `digest_version` (1) marks a corpus whose digests follow this
definition. The format is additive: a corpus without the fields still
loads, and the gates fall back to the accept/reject-only check.

The reference producer is the **native engine**:

```sh
# bake: the engine writes a sidecar, the merger seals the corpora
(cd tools/rust-replay && cargo run --release -- --digests /tmp/digests.json)
python3 tools/antlr/digests.py --engine-digests /tmp/digests.json
# verify (what CI and the three gates run)
python3 tools/antlr/digests.py --verify
(cd tools/rust-replay && cargo run --release)   # verifies as it replays
python3 tools/py-replay.py
node --stack-size=4000 tools/ts-replay.mjs   # V8 host stack for deep viability probes
```

`build_corpora.py` records the same digests when it freezes a corpus (through
the Python runtime's `parsanol`, so it needs `parsanol >= 1.8.1`).

### Which runtimes reproduce a digest

| runtime | tree digest | bound digest | notes |
|---|---|---|---|
| rust (`tools/rust-replay`) | yes | yes | the reference producer |
| python (`tools/py-replay.py`) | yes | yes | same engine, engine-side canonicalizer |
| wasm/TS (`tools/ts-replay.mjs`) | yes | yes | same engine in wasm |
| ruby (`parsanol parg test`) | **no** | n/a | acceptance-level replay only |

The Ruby runtime is not a digest consumer: `Parsanol::PARG::Artifact#parse`
returns a different tree serialization than the engine's `parse_shape` wire.
Measured over the registry: 502 of the 1799 accept-case tree digests of the
round-10 corpora differ,
identically on the gem's `:native` and `:reference` lanes and on parsanol
1.8.18.3 and 1.8.25.0 — e.g. abnf `AnBn = "a" [AnBn] "b"` gives a
two-element tree where the engine's wire has eight captures (the Ruby parse
stops at the optional and the entry wrapper swallows the rest). The Ruby
lane therefore stays on the acceptance-level gate (`parsanol parg test` over
every grammar, which is what CI runs), and the byte-identical gate is the
three engine runtimes (they agreed on all 1803 cases).

The same measurement showed the hand-baked `parsanol_tree` record (the
canonical flavors csv, ini, json, lua, toml carry a whole tree instead of a
digest) is stale on 60 of its 75 cases across 8 corpora — `json` all 9,
ladl 12, parg 19, pfs 12, mf2 5, fluent 1, smls 1, adoc 1 — because nothing
ever compared it. The digest is the verified record; `parsanol_tree` is left
as baked.

## Converter diagnostics

`coverage/ANTLR-DIAGNOSTICS.json` + `.md` persist what the converter does
with every ANTLR4 construct it cannot translate, for **every** unit (not only
the ones the ledger flags as fidelity gaps): the `counts` counters
(`predicates_dropped`, `actions_dropped`, `modes`, `modes_simulated`,
`unsupported_commands`, `token_sets`, `rule_args`, `labels_dropped`,
`charset_properties`, `element_options`), the per-kind warning counts and
the converter's own warning messages, with a vocabulary section explaining
each counter. `ledger.py` writes it on every run; standalone:

```sh
python3 tools/antlr/diagnostics.py --report /tmp/out/report.json
```
