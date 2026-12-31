# Semalume lite tier deep-grammar closure

- Generated: 2026-12-31T19:04:22+00:00
- Ledger: `coverage/ledger.json` (generated 2026-12-31T18:04:36+00:00, sha256 `25e452918e0dee85b4099d21ae631b89e9256c5291d0f2706a7684101112761b`)
- Upstream: antlr/grammars-v4 @ `7f7aa9e10e45596fd3620718409fc998b3664ec7` (2026-12-18T17:14:08-06:00)
- Lite tier languages: 733 (`lite/manifests/*.json`)

## Totals

| metric | count |
|---|---:|
| languages | 733 |
| deep (>= 1 deep PARG grammar) | 125 |
| gap (tracked, no deep grammar) | 608 |
| languages with >1 unit (duplicate) | 29 |
| units matched to deep grammars | 239 |

## Deep grammars per language

| semalume language | deep units |
|---|---:|
| abnf | 1 |
| ada | 5 |
| alloy | 1 |
| antlr | 3 |
| apex | 1 |
| apl | 1 |
| aspectj | 1 |
| awk | 1 |
| bibtex | 2 |
| bicep | 1 |
| blueprint | 1 |
| bnf | 1 |
| brainfuck | 1 |
| c | 1 |
| capnp | 1 |
| clean | 1 |
| clojure | 1 |
| cmake | 1 |
| cobol | 2 |
| codeql | 1 |
| common_lisp | 1 |
| cpp | 3 |
| croc | 1 |
| csharp | 6 |
| css | 1 |
| cypher | 1 |
| dart | 1 |
| desktop | 1 |
| dot | 1 |
| dylan | 1 |
| ebnf | 1 |
| eiffel | 2 |
| elixir | 1 |
| erlang | 1 |
| fan | 1 |
| floscript | 1 |
| fortran | 2 |
| gas | 11 |
| gdscript | 1 |
| gherkin | 1 |
| glsl | 2 |
| go | 1 |
| graphql | 1 |
| haskell | 1 |
| html | 1 |
| http | 1 |
| icon | 1 |
| idl | 1 |
| java | 9 |
| javascript | 10 |
| json | 1 |
| json5 | 1 |
| koka | 1 |
| kotlin | 2 |
| kql | 1 |
| lean | 1 |
| less | 1 |
| limbo | 1 |
| llvm | 1 |
| lua | 1 |
| make | 1 |
| matlab | 1 |
| miniscript | 1 |
| modelica | 1 |
| modula2 | 1 |
| moocode | 1 |
| objective_c | 3 |
| ocl | 2 |
| odin | 1 |
| pascal | 1 |
| pddl | 1 |
| peg | 1 |
| php | 1 |
| pike | 1 |
| postscript | 1 |
| prolog | 1 |
| promql | 1 |
| properties | 1 |
| protobuf | 2 |
| python | 6 |
| qbasic | 3 |
| r | 3 |
| racket | 2 |
| red | 1 |
| redcode | 1 |
| rego | 1 |
| restructuredtext | 1 |
| rexx | 1 |
| robot_framework | 2 |
| ruby | 1 |
| rust | 1 |
| sas | 1 |
| scala | 2 |
| scss | 1 |
| sgf | 1 |
| sieve | 1 |
| smalltalk | 2 |
| snobol | 1 |
| snowball | 1 |
| solidity | 1 |
| sparql | 1 |
| spice | 1 |
| sql | 41 |
| stan | 1 |
| supercollider | 1 |
| swift | 4 |
| tcl | 1 |
| teal | 1 |
| terraform | 1 |
| thrift | 1 |
| tnt | 1 |
| toml | 1 |
| turtle | 2 |
| velocity | 1 |
| verilog | 4 |
| vhdl | 2 |
| wast | 1 |
| webidl | 1 |
| wren | 1 |
| xml | 1 |
| xpath | 4 |
| xquery | 1 |
| yara | 1 |
| zig | 1 |
| zone | 1 |

## Duplicates (more than one unit per language — tracked, not errors)

| semalume language | units |
|---|---:|
| ada | 5 |
| antlr | 3 |
| bibtex | 2 |
| cobol | 2 |
| cpp | 3 |
| csharp | 6 |
| eiffel | 2 |
| fortran | 2 |
| gas | 11 |
| glsl | 2 |
| java | 9 |
| javascript | 10 |
| kotlin | 2 |
| objective_c | 3 |
| ocl | 2 |
| protobuf | 2 |
| python | 6 |
| qbasic | 3 |
| r | 3 |
| racket | 2 |
| robot_framework | 2 |
| scala | 2 |
| smalltalk | 2 |
| sql | 41 |
| swift | 4 |
| turtle | 2 |
| verilog | 4 |
| vhdl | 2 |
| xpath | 4 |

## Tracked gaps

Each gap language has no unit in `coverage/ledger.json` whose `semalume_language` matches it. The explicit tracked gap reason recorded in `closure.json` is:

> no ANTLR grammars-v4 unit in coverage/ledger.json matches this Semalume language id — tracked gap (hand-written deep grammar or grammars-v4 port needed)

Gap languages (608):

  abap, actionscript, actionscript_pygments, addmusick, adl, adoc, agda, aheui
  ambienttalk, amdgpu, ampl, androidbp, antlr_actionscript, antlr_cpp
  antlr_csharp, antlr_java, antlr_objc, antlr_perl, antlr_python, antlr_ruby
  apache, apdl, apiblueprint, apple_script, arduino, armasm, arrow, arturo
  asc, asciichem, asn1, aspx_cs, aspx_vb, asymptote, augeas, autohotkey
  autoit, bare, basemake, bash_pygments, batch_pygments, batchfile, bbcbasic
  bbcode, bc, bdd, befunge, berry, biml, blitzbasic, blitzmax, boa, boo
  boogie, bpf, bqn, brightscript, bsl, bst, bugs, c_objdump, c_pygments, ca65
  cadl, camkes, capdl, carbon, cbmbas, cddl, ceylon, cfengine3, cfm, cfs
  cfscript, chaiscript, chapel, charmci, cheetah, cirru, cisco_ios, clay, cmhg
  cobolfree, codeowners, coffeescript, coldfusion_markup_pygments, comal
  componentpascal, conf, console, cplint, cpp_objdump, cpp_pygments, cpsa
  crmsh, cryptol, crystal, csharp_pygments, csound, csound_document
  csound_score, css_django, css_genshitext, css_lasso, css_mako
  css_mozpreproc, css_myghty, css_php, css_pygments, css_ruby, css_smarty
  css_ul4, csvs, cuda, cython, d, d_objdump, d_pygments, dafny, dasm16
  datastudio, dax, debcontrol, debiansources, delphi_pygments, devicetree, dg
  diff, digdag, django_pygments, docker, doscon, doscon_session, dpatch, dtd
  duel, dylan_console, dylan_console_session, dylan_lid, dylan_pygments
  earl_grey, easytrieve, ec, ecl, eex, elixir_pygments, elm, elpi, email, epp
  erb, erb_pygments, escape, evoque, execline, express, extempore, ezhil
  factor, fancy, felix, fennel, fift, fish, flatline, fluent, forth
  fortranfixed, foxpro, freefem, fsharp, fstar, func, futhark, gap
  gap_console, gap_console_session, gcode, generic_aspx_pygments, genshi
  genshi_markup_pygments, genshitext, gettext, ghc_cmm, ghc_core, gjs, gleam
  gnuplot, golo, gooddata_cl, googlesql, gosu, gosu_template, gradle, groff
  groovy, gsql, gts, hack, haml, handlebars, handlebars_pygments, hare, haxe
  hcl, hexdump, hlsl, hocon, hql, hsail, hspec, html_cheetah, html_django
  html_evoque, html_genshi, html_handlebars, html_lasso, html_mako
  html_myghty, html_ng2, html_php, html_pygments, html_smarty, html_twig
  html_ul4, html_velocity, hxml, hybris, hylang, i6t, idlang, idris
  idris_pygments, iecst, iex, iex_session, igorpro, inform6, inform7, ini, io
  ioke, irb, irb_output, irc, isabelle, isbl, j, jags, janet, jasmin
  java_pygments, javascript_cheetah, javascript_django, javascript_lasso
  javascript_mako, javascript_mozpreproc, javascript_myghty, javascript_php
  javascript_pygments, javascript_ruby, javascript_smarty, jcl, jinja, jlcon
  jlcon_session, jmespath, js_genshitext, js_ul4, jsgf, jsl, jslt
  json_bare_object, json_doc, json_pygments, jsonld, jsonnet, jsp
  jsp_root_pygments, jsx, julia, julia_pygments, juttle, k, kal, kconfig
  kick_assembler, kmsg, kuin, ladl, lasso, lasso_pygments, ldapconf, ldif
  lean4, lighttpd, lilypond, liquid, literate_agda, literate_coffeescript
  literate_cryptol, literate_haskell, literate_idris, livescript, llvm_mir
  llvm_mir_body, lml, logos, logtalk, lsl, luau, lustre, lutin, m68k
  macaulay2, magik, mako, maple, maql, markdown, mask, mason, mathematica
  matlab_pygments, matlabsession, matlabsession_session, maxima, mcfunction
  mcschema, meson, mf2, mime, minid, minizinc, mips, moin, mojo, monkey, monte
  moonscript, mosel, mozhashpreproc, mozpercentpreproc, mql, mscgen, msgtrans
  mupad, mxml, myghty, mysql, nasm, ncl, nemerle, nesasm, nesc, nestedtext
  newlisp, newspeak, ng2, nginx, nial, nim, nit, nix, nodejsrepl
  nodejsrepl_session, notmuch, nsis, numba_ir, numpy, nusmv, objdump
  objdump_nasm, objective_c_pygments, objective_cpp, objective_j, ocaml
  octave, omg_idl, ooc, opa, openedge, openscad, opentype_feature_file, org
  output, p4, pacmanconf, pan, parasail, parg, pawn, pdf, perl, perl6
  perl_pygments, pfs, phix, php_pygments, php_startinline_pygments, pig
  pkgconfig, plaintext, plist, plpgsql, plsql, pointless, pony, portugol
  postgres_explain, postgresql, pov, powershell, powershell_pygments, praat
  procfile, promela, prometheus, prql, psql, psql_regex_pygments, psql_session
  psysh, psysh_session, ptx, pubid, pug, puppet, pwsh_session
  pwsh_session_session, py2tb, py_ul4, pycon, pypylog, pytb, python2
  python_console_base_pygments, python_console_inner, python_pygments, q, qlik
  qml, qvto, ragel, ragel_c, ragel_cpp, ragel_d, ragel_em, ragel_java
  ragel_objc, ragel_ruby, rawtoken, rconsole, rconsole_session, rd, reasonml
  rebol, registry, rell, rescript, resourcebundle, ride, rita, rml
  rng_compact, roboconf_graph, roboconf_instances, robotframework, rocq, rql
  rsl, ruby_pygments, s_pygments, sarl, sass, savi, scaml, scdoc, scheme
  scilab, sed, shell, shen, shexc, silver, singularity, slash
  slash_language_pygments, slice, slim, slurm, smali, smarty, smarty_pygments
  smithy, sml, smls, snbt, sophia, sourceslist, sp, spec, sqf, sql_jinja
  sql_pygments, sqlite3, sqlite3_session, squidconf, srcinfo, ssh, ssp, stata
  svelte, swig, systemd, systemverilog, syzlang, syzprog, tablegen, tact
  tads3, tal, tap, tasm, tcsh, tcshcon, tcshcon_session, tea
  tea_template_root_pygments, tealang_pygments, teratermmacro, termcap
  terminfo, tex, tex_pygments, ti, tid, tlb, tls, todotxt, trafficscript
  treetop, treetop_base_pygments, tsql, tsx, ttcn3, tulip, twig, twig_pygments
  typescript, typoscript, typoscriptcssdata, typoscripthtmldata, typst, ucode
  ul4, unicon, unixconfig, urbiscript, urlencoded, usd, vala, vb, vb_pygments
  vbscript, vcl, vclsnippets, vctreestatus, velocity_pygments, verifpal, veryl
  vgl, viml, visualprolog, visualprologgrammar, vue, vyper, wdiff, wgsl
  whiley, wikitext, wollok, wowtoc, x10, xml_cheetah, xml_django, xml_evoque
  xml_lasso, xml_mako, xml_myghty, xml_php, xml_pygments, xml_ruby, xml_smarty
  xml_ul4, xml_velocity, xojo, xorg, xpp, xslt, xtend, xul_mozpreproc, yaml
  yaml_jinja, yaml_pygments, yang, zeek, zephir

