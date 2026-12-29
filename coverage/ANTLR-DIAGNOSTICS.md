# ANTLR -> PARG converter diagnostics

- Generated: 2026-12-29T20:37:55+00:00
- Upstream: antlr/grammars-v4 @ `7f7aa9e10e45596fd3620718409fc998b3664ec7` (2026-12-18T17:14:08-06:00)
- Converter: `tools/antlr/antlr_to_parg.py`
- Per-unit detail: `coverage/ANTLR-DIAGNOSTICS.json` (same `units` map as this file's tables)

What the port does with every ANTLR4 construct it cannot translate.  Nothing here is silent: the converter counts each occurrence and records a warning per site.

## Counters (all units)

| counter | label | occurrences |
|---|---|---:|
| `predicates_dropped` | semantic predicates dropped | 614 |
| `actions_dropped` | embedded actions dropped | 987 |
| `modes` | lexer modes not simulated | 421 |
| `modes_simulated` | lexer modes lowered into the state slot | 232 |
| `unsupported_commands` | lexer commands not simulated | 205 |
| `token_sets` | token-level `~` sets approximated | 40 |
| `rule_args` | rule arguments / return values dropped | 6 |
| `labels_dropped` | element and alternative labels dropped | 8442 |

## Warning kinds

| kind | meaning | warnings |
|---|---|---:|
| `predicate` | semantic predicate dropped | 614 |
| `action` | embedded action dropped | 987 |
| `mode` | lexer mode not simulated | 189 |
| `command` | lexer command not simulated | 205 |
| `token-set` | token-level `~` set approximated | 40 |
| `rule-arg` | rule argument dropped | 6 |
| `trivia` | trivia/skip precedence note | 1 |
| `rename` | rule renamed for PARG | 60 |
| `token-layer` | (undocumented kind) | 3 |

## Unsupported constructs by kind

| kind | warnings |
|---|---:|
| `action` | 987 |
| `predicate` | 614 |
| `command` | 205 |
| `mode` | 189 |
| `token-set` | 40 |
| `rule-arg` | 6 |

200 of 556 units carry at least one dropped, simulated or approximated construct.

## Vocabulary

- `predicates_dropped` — **semantic predicates dropped**. ANTLR `{ ... }?` / `{ ... }` action predicates are not translated: the grammar accepts everything the predicate would have accepted (and, for a `{...}?` gated alternative, everything it would have rejected).  PARG has no semantic predicate; a port that needs one is an engine requirement, not a converter bug.
- `actions_dropped` — **embedded actions dropped**. `{ ... }` blocks are removed from the rule body.  They never affect the accepted language, only the ANTLR-side tree/listener output.
- `modes` — **lexer modes not simulated**. a `mode ...;` block the converter cannot lower into the PARG state slot (a `popMode` with several push parents, or `-> more`): its rules stay unused outside the default mode, so input that needs the mode rejects.  An engine mode stack + `more` buffer is required.
- `modes_simulated` — **lexer modes lowered into the state slot**. the mode machine WAS lowered (`state <slot>: string` + `switch <slot> { ... }` dispatchers), so the mode declarations are not a dropped feature — recorded because the lowering is a simulation whose soundness preconditions the converter checked.
- `unsupported_commands` — **lexer commands not simulated**. `pushMode`/`popMode`/`mode`/`type`/`channel` commands the converter could not lower (a command on a rule the state-slot plan does not reach, or a mode machine that needs a stack).
- `token_sets` — **token-level `~` sets approximated**. `~( A | B )` on a token reference is lowered to a negative lookahead on every excluded element before any character.  The approximation is exact for the character-level complement but not for token boundaries (a longer token starting with an excluded prefix).
- `rule_args` — **rule arguments / return values dropped**. `rule[args]` / `returns [ ... ]`: the arguments and the actions that read them are removed.
- `labels_dropped` — **element and alternative labels dropped**. `x=rule` element labels and `#Alt` alternative labels are not tree nodes in the PARG port (the capture profile names tokens instead).
- `charset_properties` — **charset properties PARG cannot name**. `\p{...}` properties with no PARG equivalent; baked as exact code-point range tables where the Unicode data is available, otherwise reported.
- `element_options` — **element options dropped**. ANTLR `{ ... }` element options on a token reference.

## Units with dropped predicates or actions

`pred` = semantic predicates dropped, `act` = embedded actions dropped, `mode` = modes not simulated, `sim` = modes lowered into the state slot, `cmd` = lexer commands not simulated, `~set` = token-level `~` sets approximated, `args` = rule arguments dropped.

| unit | kind | pred | act | mode | sim | cmd | ~set | args |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `abc` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `ada_ada2012` | parser | 3 | 65 | 1 | 1 | 0 | 0 | 0 |
| `ada_ada2022` | parser | 3 | 65 | 1 | 1 | 0 | 0 | 0 |
| `antlr_antlr2` | parser | 0 | 4 | 5 | 0 | 3 | 0 | 0 |
| `antlr_antlr3` | parser | 0 | 4 | 5 | 0 | 3 | 0 | 0 |
| `antlr_antlr4` | parser | 0 | 2 | 2 | 0 | 0 | 0 | 0 |
| `apex` | combined | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| `arden` | parser | 0 | 0 | 4 | 4 | 0 | 0 | 0 |
| `asm_ptx_ptx-isa-1.0` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `asn_asn_3gpp` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `aspectj` | parser | 0 | 0 | 4 | 4 | 0 | 0 | 0 |
| `autocode` | parser | 0 | 0 | 2 | 0 | 1 | 0 | 0 |
| `awk` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `basic_fullbasic` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `basic_minimalbasic` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `bcpl` | parser | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| `bencoding` | parser | 0 | 2 | 1 | 1 | 0 | 0 | 0 |
| `bison` | parser | 0 | 1 | 1 | 1 | 0 | 0 | 0 |
| `bnf` | parser | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `c` | parser | 17 | 6 | 0 | 0 | 0 | 0 | 0 |
| `clazz` | parser | 12 | 16 | 0 | 0 | 0 | 0 | 2 |
| `cpp_cpp14` | parser | 2 | 0 | 0 | 0 | 0 | 1 | 0 |
| `cpp_cpp20` | parser | 0 | 0 | 0 | 0 | 2 | 3 | 0 |
| `cpp_cpp23` | parser | 0 | 0 | 0 | 0 | 2 | 3 | 0 |
| `csharp_v15` | parser | 51 | 2 | 2 | 2 | 0 | 0 | 0 |
| `csharp_v6_CSharp` | parser | 0 | 22 | 0 | 0 | 0 | 0 | 0 |
| `csharp_v6_csharp` | parser | 4 | 12 | 4 | 0 | 3 | 0 | 0 |
| `csharp_v6_csharppreprocessor` | parser | 0 | 34 | 4 | 0 | 3 | 0 | 0 |
| `csharp_v7` | parser | 4 | 12 | 4 | 0 | 3 | 0 | 0 |
| `csharp_v8-spec` | parser | 14 | 45 | 13 | 0 | 8 | 0 | 0 |
| `curl` | parser | 0 | 22 | 2 | 2 | 0 | 0 | 0 |
| `dart2` | parser | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| `databank` | combined | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `eiffel_eiffel` | parser | 3 | 1 | 0 | 0 | 0 | 0 | 0 |
| `eiffel_eiffelnoskip` | parser | 3 | 1 | 0 | 0 | 0 | 0 | 0 |
| `fortran_fortran77` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `fortran_fortran90` | parser | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| `freedesktop_desktop-entry` | parser | 0 | 0 | 9 | 0 | 2 | 0 | 0 |
| `gdscript` | parser | 0 | 8 | 0 | 0 | 0 | 0 | 0 |
| `gerber` | parser | 0 | 0 | 2 | 2 | 0 | 0 | 0 |
| `gherkin` | parser | 0 | 0 | 76 | 76 | 0 | 0 | 0 |
| `glsl_glsl` | parser | 0 | 0 | 13 | 0 | 1 | 0 | 0 |
| `glsl_glslpre` | parser | 0 | 0 | 13 | 0 | 1 | 0 | 0 |
| `golang` | parser | 7 | 2 | 1 | 1 | 0 | 0 | 0 |
| `graphstream-dgs` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `gvpr` | parser | 2 | 1 | 0 | 0 | 0 | 0 | 0 |
| `haskell` | parser | 0 | 6 | 0 | 0 | 0 | 0 | 0 |
| `html` | parser | 0 | 0 | 4 | 4 | 0 | 0 | 0 |
| `icalendar` | combined | 0 | 0 | 0 | 0 | 0 | 4 | 0 |
| `ixml` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `java_java` | parser | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| `java_java9` | parser | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| `java_java9_Cpp` | lexer | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| `java_java9_Dart` | lexer | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| `javadoc` | parser | 0 | 3 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript` | combined | 12 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript_CSharp` | combined | 12 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript_CSharpSharwell` | combined | 12 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript_Go` | combined | 8 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript_JavaScript` | combined | 12 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript_Python3` | combined | 12 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_ecmascript_TypeScript` | combined | 12 | 11 | 0 | 0 | 0 | 0 | 0 |
| `javascript_javascript` | parser | 16 | 18 | 1 | 1 | 0 | 0 | 0 |
| `javascript_jsx` | parser | 15 | 22 | 4 | 0 | 4 | 0 | 0 |
| `javascript_typescript` | parser | 17 | 9 | 1 | 1 | 0 | 0 | 0 |
| `kirikiri-tjs` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `kotlin_kotlin` | parser | 0 | 0 | 10 | 0 | 22 | 0 | 0 |
| `kotlin_kotlin-formal` | parser | 0 | 0 | 3 | 3 | 0 | 0 | 0 |
| `langium` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `less` | parser | 0 | 0 | 2 | 2 | 0 | 0 | 0 |
| `lil` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `lobster` | parser | 0 | 8 | 0 | 0 | 0 | 0 | 0 |
| `logo_ucb-logo` | combined | 4 | 13 | 0 | 0 | 0 | 1 | 1 |
| `lpc` | combined | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| `lrc` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `lua` | parser | 1 | 2 | 0 | 0 | 0 | 0 | 0 |
| `lucene` | parser | 0 | 0 | 2 | 2 | 0 | 0 | 0 |
| `mermaid` | parser | 0 | 0 | 3 | 3 | 0 | 0 | 0 |
| `modula2pim4` | combined | 0 | 6 | 0 | 0 | 0 | 0 | 0 |
| `objc` | parser | 0 | 0 | 4 | 4 | 0 | 1 | 0 |
| `objc_one-step-processing` | parser | 0 | 0 | 4 | 4 | 0 | 0 | 0 |
| `objc_two-step-processing` | parser | 0 | 0 | 3 | 3 | 0 | 0 | 0 |
| `occam` | parser | 0 | 6 | 0 | 0 | 0 | 0 | 0 |
| `pegen` | parser | 0 | 1 | 5 | 0 | 6 | 0 | 0 |
| `pgn` | combined | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `php` | parser | 0 | 13 | 10 | 0 | 8 | 0 | 0 |
| `pilot` | parser | 0 | 0 | 1 | 1 | 0 | 1 | 0 |
| `plantUML` | parser | 0 | 0 | 3 | 3 | 0 | 0 | 0 |
| `properties` | parser | 0 | 0 | 2 | 0 | 3 | 0 | 0 |
| `protobuf_protobuf3` | combined | 5 | 7 | 0 | 0 | 0 | 0 | 0 |
| `python_python` | parser | 6 | 14 | 0 | 0 | 0 | 0 | 0 |
| `python_python2` | combined | 1 | 10 | 0 | 0 | 0 | 0 | 0 |
| `python_python2-js` | combined | 1 | 10 | 0 | 0 | 0 | 0 | 0 |
| `python_python3` | parser | 4 | 8 | 0 | 0 | 0 | 0 | 0 |
| `python_python3_14` | parser | 0 | 0 | 32 | 32 | 0 | 0 | 0 |
| `qif` | parser | 0 | 0 | 2 | 2 | 0 | 0 | 0 |
| `r` | combined | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| `r_Java` | parser | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| `r_Python3` | parser | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| `reaper` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `restructuredtext` | combined | 0 | 0 | 0 | 0 | 0 | 15 | 0 |
| `rex` | parser | 0 | 1 | 5 | 0 | 6 | 0 | 0 |
| `rexx` | parser | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| `robotalk` | parser | 0 | 0 | 1 | 0 | 1 | 0 | 0 |
| `ruby` | parser | 0 | 0 | 2 | 2 | 0 | 0 | 0 |
| `rust` | parser | 2 | 3 | 0 | 0 | 0 | 0 | 0 |
| `scala_scala3` | parser | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| `self` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `solidity` | parser | 0 | 0 | 3 | 0 | 2 | 0 | 0 |
| `spass` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `spice` | combined | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| `sql_informix-sql` | parser | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| `sql_mysql_Oracle` | parser | 119 | 170 | 0 | 0 | 36 | 0 | 0 |
| `sql_mysql_Oracle_original` | parser | 121 | 168 | 0 | 0 | 34 | 0 | 0 |
| `sql_plsql` | parser | 18 | 6 | 0 | 0 | 1 | 0 | 0 |
| `sql_postgresql` | parser | 1 | 16 | 5 | 0 | 6 | 0 | 0 |
| `sql_sqlite` | parser | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| `sql_starrocks` | parser | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `stringtemplate_st` | parser | 0 | 11 | 2 | 2 | 0 | 0 | 0 |
| `stringtemplate_stg` | parser | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| `swift-fin` | parser | 0 | 0 | 3 | 0 | 6 | 0 | 0 |
| `swift_swift2` | combined | 12 | 0 | 0 | 0 | 0 | 0 | 0 |
| `swift_swift3` | combined | 16 | 1 | 0 | 0 | 0 | 0 | 2 |
| `swift_swift5` | parser | 22 | 5 | 4 | 4 | 0 | 0 | 0 |
| `tcl` | parser | 0 | 0 | 0 | 0 | 0 | 3 | 0 |
| `tcpdump` | combined | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| `tinyos_nesc` | parser | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `tnsnames` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `toml` | parser | 0 | 0 | 3 | 0 | 1 | 0 | 0 |
| `unreal_angelscript` | parser | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| `v` | combined | 7 | 0 | 0 | 0 | 0 | 0 | 0 |
| `vba_vba_cc` | combined | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| `velocity` | parser | 0 | 1 | 5 | 0 | 5 | 0 | 0 |
| `verilog_systemverilog_systemverilog` | parser | 0 | 0 | 22 | 0 | 8 | 0 | 0 |
| `verilog_systemverilog_systemverilogpre` | parser | 0 | 0 | 22 | 0 | 8 | 0 | 0 |
| `verilog_verilog_verilog` | parser | 0 | 0 | 23 | 23 | 0 | 0 | 0 |
| `verilog_verilog_verilogpre` | parser | 0 | 0 | 23 | 23 | 0 | 0 | 0 |
| `wat` | parser | 0 | 0 | 5 | 0 | 4 | 0 | 0 |
| `wkt` | parser | 0 | 0 | 1 | 1 | 0 | 0 | 0 |
| `xml` | parser | 0 | 0 | 2 | 0 | 4 | 0 | 0 |
| `xpath_xpath20` | parser | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `xpath_xpath31` | parser | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `xpath_xpath4` | parser | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `xquery_xquery4` | parser | 1 | 3 | 5 | 0 | 1 | 0 | 0 |
| `xsd-regex` | parser | 0 | 0 | 3 | 0 | 5 | 0 | 0 |
| `yara` | parser | 0 | 0 | 4 | 4 | 0 | 0 | 0 |
| `z_z` | parser | 3 | 1 | 1 | 1 | 0 | 0 | 0 |
| `z_zoperator` | parser | 0 | 1 | 1 | 1 | 0 | 0 | 0 |

`vocab` in the JSON file carries the same vocabulary this table uses.
