# frozen_string_literal: true

# PARG side of the ANTLR-port benchmark.
#
# Loads one compiled artifact once, then for each input in a manifest:
#   1. parses it once (warmup; also registers the grammar in the native
#      engine on the first call) to record accept/reject;
#   2. if accepted, parses it REPEATS times with the native engine
#      (Parsanol::PARG::Artifact#parse default mode: :native) and records
#      each wall-clock duration in seconds.
#
# Usage:
#   ruby parg_bench.rb ARTIFACT ENTRY MANIFEST OUT [REPEATS] [TIMEOUT_S]
#
# MANIFEST: JSON array of {"file": relative id, "path": filesystem path}
# OUT: JSON {grammar: {...}, results: [{file, accepted, error, times:[...]}]}

require "json"
require "parsanol"
require "timeout"

artifact_path, entry, manifest_path, out_path, repeats_s, timeout_s = ARGV
repeats = (repeats_s || "5").to_i
limit = (timeout_s || "30").to_f

artifact = Parsanol::PARG::Artifact.from_json(File.read(artifact_path))
manifest = JSON.parse(File.read(manifest_path))

clock = Process::CLOCK_MONOTONIC
ns = Process::CLOCK_MONOTONIC

results = manifest.map do |item|
  text = File.read(item["path"], mode: "rb").force_encoding("UTF-8")
  rec = { "file" => item["file"], "accepted" => false, "times" => [] }
  unless text.valid_encoding?
    rec["error"] = "invalid_encoding"
    next rec
  end

  begin
    Timeout.timeout(limit) { artifact.parse(entry, text) }
    rec["accepted"] = true
  rescue Timeout::Error
    rec["error"] = "timeout"
  rescue Parsanol::ParseFailed
    rec["error"] = "ParseFailed"
  rescue StandardError => e
    rec["error"] = "#{e.class}: #{e.message}"[0, 120]
  end

  next rec unless rec["accepted"]

  times = []
  repeats.times do
    t0 = Process.clock_gettime(clock, :nanosecond)
    begin
      artifact.parse(entry, text)
    rescue StandardError => e
      rec["error"] = "#{e.class}: #{e.message}"[0, 120]
      rec["accepted"] = nil
      times = []
      break
    end
    t1 = Process.clock_gettime(clock, :nanosecond)
    times << ((t1 - t0) / 1_000_000_000.0)
  end
  rec["times"] = times if rec["accepted"]
  rec
end

out = {
  "grammar" => {
    "artifact" => File.basename(artifact_path.to_s),
    "gem_version" => Parsanol::VERSION,
    "ruby" => RUBY_VERSION,
    "entry" => entry,
    "mode" => "native",
    "repeats" => repeats,
  },
  "results" => results,
}

File.write(out_path, JSON.generate(out))
