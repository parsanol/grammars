# The language-pack receipt harness

Receipt behind parsanol/grammars#74 (the language pack):
`results/2026-12-31-language-pack.md` (machine-readable twins:
`results/2026-12-31-language-pack.measure.json` and
`results/2026-12-31-language-pack.smoke.json`).

The pack itself is generated build output (`pack/` is gitignored — see
`tools/pack/README.md`); these files record what the build at the
receipt's registry commit produced and how fast the runtime door opens
its artifacts.

## How the receipt was produced

```sh
# build the full pack (733 lite + 564 deep) into the gitignored pack/
python3 tools/pack/build_pack.py --jobs 32

# consistency: every index checksum matches its .pargc, no stray file
python3 tools/pack/verify_pack.py --pack pack

# top-language smoke: valid sample parses, invalid sample rejects
python3 tools/pack/smoke.py --pack pack --json

# sizes and per-language load times through parsanol.langs
python3 tools/pack/measure.py --pack pack --json
```

`build_pack.py` needs the Ruby `parsanol` CLI (the PARG compiler) and
the Python `parsanol` runtime (the packer); `smoke.py` needs the Python
runtime; `measure.py` needs a parsanol-python with `parsanol.langs`
(parsanol-python#PR for #74). The receipt names the exact versions.

A second full build into a separate output directory was diffed against
the first (`diff -r`): all 1,297 `.pargc` artifacts are byte-identical;
the index differs only in the `provenance.repo_commit` field (the two
builds ran at two consecutive commits with identical registry inputs).
At a fixed commit the index is a pure function of the inputs (asserted
by the builder test and by the CI subset check).

## Files

- `results/2026-12-31-language-pack.md` — the dated receipt.
- `results/2026-12-31-language-pack.measure.json` — `measure.py --json`.
- `results/2026-12-31-language-pack.smoke.json` — `smoke.py --json`.
