// The registry's TypeScript replay gate: every artifact replays its
// embedded corpus through the wasm runtime — accept cases parse, reject
// cases refuse, and every digest a corpus case carries is reproduced byte
// for byte: the canonical sha256 of the parse tree and of the entry's bound
// output (grammars#6 acceptance item (e): the 4-runtime replay is
// byte-identical, not acceptance-identical). Generic by construction.
import { readdirSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const { PargRuntime, initialize, canonicalSha256 } = await import("parsanol/browser");
await initialize(readFileSync(require.resolve("parsanol/wasm")));

const artifactsDir = join(root, "artifacts");
const corporaDir = join(root, "corpora");
const digest = (value) => `sha256:${canonicalSha256(value)}`;

const artifacts = readdirSync(artifactsDir).filter((f) => f.endsWith(".json"));
if (artifacts.length === 0) throw new Error("no artifacts found");

let cases = 0;
let treeDigests = 0;
let boundDigests = 0;
for (const file of artifacts) {
  const flavor = file.replace(/\.json$/, "");
  const artifactJson = readFileSync(join(artifactsDir, file), "utf8");
  const envelope = JSON.parse(artifactJson);
  const entry = envelope.default_entry ?? Object.keys(envelope.entries ?? {})[0];
  if (!entry) throw new Error(`${file}: no entry`);
  const corpusPath = join(corporaDir, flavor, "corpus.json");
  let casesDoc;
  try {
    casesDoc = JSON.parse(readFileSync(corpusPath, "utf8"));
  } catch {
    console.log(`[replay] ${flavor}: no corpus, skipped`);
    continue;
  }
  const rt = new PargRuntime(artifactJson);
  try {
    for (const c of casesDoc.cases) {
      let shape = null;
      const outcome = (() => {
        try {
          shape = rt.parseShape(c.input, entry);
          return true;
        } catch {
          return false;
        }
      })();
      const wants = c.kind === "accept";
      if (outcome !== wants) {
        throw new Error(
          `${corpusPath}: ${JSON.stringify(c.input)} parsed=${outcome} but the case is ${c.kind}`,
        );
      }
      cases += 1;
      if (c.tree_hash === undefined) continue;
      if (shape === null) {
        throw new Error(`${corpusPath}: ${JSON.stringify(c.input)} carries a digest but did not parse`);
      }
      const tree = digest(shape);
      const wantTree = c.tree_hash;
      if (tree !== wantTree) {
        throw new Error(
          `${corpusPath}: ${JSON.stringify(c.input)} parse tree digest ${tree} != the recorded ${wantTree}`,
        );
      }
      treeDigests += 1;
      if (c.bound_hash !== undefined) {
        const bound = digest(rt.applyBindings(shape));
        if (bound !== c.bound_hash) {
          throw new Error(
            `${corpusPath}: ${JSON.stringify(c.input)} bound output digest ${bound} != the recorded ${c.bound_hash}`,
          );
        }
        boundDigests += 1;
      }
    }
  } finally {
    rt.artifact.free();
  }
  console.log(`[replay] ${flavor}: corpus replayed through wasm`);
}
console.log(
  `[replay] ${artifacts.length} artifacts, ${cases} corpus cases, ` +
    `${treeDigests} tree digests, ${boundDigests} bound digests — green`,
);
