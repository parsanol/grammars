//! The registry's rust replay gate: every artifact's embedded suite
//! runs green on the native engine, every corpus accept case parses
//! (reject cases refuse), and every digest a corpus case carries is
//! reproduced byte for byte — the canonical sha256 of the parse tree and
//! of the entry's bound output (grammars#6 acceptance item (e): the
//! 4-runtime replay is byte-identical, not acceptance-identical).
//! Generic by construction — no fleet size, no sibling-repo fixtures.
//!
//! The native engine is the digest reference: `--digests OUT.json` writes
//! the digests of every corpus accept case (one `{tree, bound}` record per
//! case, in corpus order) for tools/antlr/digests.py to merge into the
//! frozen corpora.  The Python and wasm gates then verify the same values.

use std::path::PathBuf;

/// The canonical digest of a value tree, as the engine computes it.
fn digest(value: &serde_json::Value) -> String {
    format!(
        "sha256:{}",
        parsanol::parg::canonical::canonical_sha256(value).expect("canonical sha256")
    )
}

fn main() {
    let root = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap())
        .parent()
        .expect("tools/")
        .parent()
        .expect("repo root")
        .to_path_buf();

    let args: Vec<String> = std::env::args().collect();
    let mut bake_path: Option<String> = None;
    let mut i = 1;
    while i < args.len() {
        if args[i] == "--digests" && i + 1 < args.len() {
            bake_path = Some(args[i + 1].clone());
            i += 2;
        } else {
            panic!("unknown argument: {}", args[i]);
        }
    }

    let artifacts: Vec<PathBuf> = std::fs::read_dir(root.join("artifacts"))
        .expect("artifacts/")
        .filter_map(|e| {
            let p = e.expect("dir entry").path();
            (p.extension().and_then(|e| e.to_str()) == Some("json")).then_some(p)
        })
        .collect();
    assert!(!artifacts.is_empty(), "no artifacts found");

    let mut checked = 0usize;
    for artifact_path in &artifacts {
        let text = std::fs::read_to_string(artifact_path).expect("artifact reads");
        let artifact = parsanol::PargArtifact::from_json(&text)
            .unwrap_or_else(|e| panic!("{}: envelope rejected: {e}", artifact_path.display()));
        let failures = artifact.run_tests();
        assert!(
            failures.is_empty(),
            "{} embedded suite failures: {failures:?}",
            artifact_path.display()
        );
        checked += 1;
        println!("[replay] {} embedded suite green", artifact_path.display());
    }

    let corpora: Vec<PathBuf> = std::fs::read_dir(root.join("corpora"))
        .expect("corpora/")
        .filter_map(|e| {
            let p = e.expect("dir entry").path().join("corpus.json");
            p.is_file().then_some(p)
        })
        .collect();
    assert!(!corpora.is_empty(), "no corpora found");

    let mut cases = 0usize;
    let mut digested = 0usize;
    let mut bound_checked = 0usize;
    let mut baked = serde_json::Map::new();
    for corpus_path in &corpora {
        let doc: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(corpus_path).expect("corpus reads"))
                .expect("corpus json");
        let flavor = doc["grammar"].as_str().expect("grammar").to_string();
        let artifact_text = std::fs::read_to_string(
            root.join("artifacts").join(format!("{flavor}.json")),
        )
        .unwrap_or_else(|e| panic!("{}: artifact for the corpus: {e}", corpus_path.display()));
        let artifact = parsanol::PargArtifact::from_json(&artifact_text).expect("artifact loads");
        let entry = artifact
            .default_entry()
            .unwrap_or_else(|| panic!("{}: the artifact has no default entry", corpus_path.display()))
            .to_string();
        let mut records = Vec::new();
        for case in doc["cases"].as_array().expect("cases") {
            let input = case["input"].as_str().expect("input");
            let parsed = artifact.parse_shape(&entry, input);
            let outcome = parsed.is_ok();
            let wants_accept = case["kind"] == "accept";
            assert_eq!(
                outcome, wants_accept,
                "{}: {:?} parsed={} but the case is {}",
                corpus_path.display(),
                input,
                outcome,
                case["kind"]
            );
            cases += 1;
            let shape = match &parsed {
                Ok(shape) => shape,
                Err(_) => {
                    assert!(
                        case["tree_hash"].is_null(),
                        "{}: a reject case must not carry a tree digest",
                        corpus_path.display()
                    );
                    continue;
                }
            };
            let tree = digest(shape);
            let bound = digest(
                &artifact
                    .apply_bindings(&entry, shape)
                    .unwrap_or_else(|e| panic!("{}: bindings: {e}", corpus_path.display())),
            );
            if bake_path.is_some() {
                records.push(serde_json::json!({
                    "tree": tree,
                    "bound": bound,
                }));
            }
            if bake_path.is_none() {
                if let Some(want) = case["tree_hash"].as_str() {
                    assert_eq!(
                        tree, want,
                        "{}: {:?} parse tree differs from the recorded digest",
                        corpus_path.display(),
                        input
                    );
                    digested += 1;
                }
                if let Some(want) = case["bound_hash"].as_str() {
                    assert_eq!(
                        bound, want,
                        "{}: {:?} bound output differs from the recorded digest",
                        corpus_path.display(),
                        input
                    );
                    bound_checked += 1;
                }
            }
        }
        if bake_path.is_some() {
            baked.insert(flavor, serde_json::Value::Array(records));
        }
        println!("[replay] {} corpus replayed", corpus_path.display());
    }

    if let Some(path) = bake_path {
        std::fs::write(
            &path,
            serde_json::to_string(&serde_json::Value::Object(baked)).expect("digest json"),
        )
        .expect("write digest sidecar");
        println!("[replay] digests written to {path}");
    }

    println!(
        "[replay] {checked} artifacts, {cases} corpus cases, {digested} tree digests, \
         {bound_checked} bound digests — green"
    );
}
