# frozen_string_literal: true

# Runs a list of example inputs against a compiled PARG artifact and records
# the parse outcome for each. Used by tools/antlr/build_corpora.py.
#
# Usage: ruby tools/antlr/run_examples.rb ARTIFACT ENTRY MANIFEST OUT
#   MANIFEST: JSON array of {"file": relative id, "path": filesystem path}
#   OUT: JSON array of {"file": id, "status": "accept"|"reject"|"timeout"|"skip"}

require "json"
require "parsanol"
require "timeout"

artifact = Parsanol::PARG::Artifact.from_json(File.read(ARGV[0]))
entry = ARGV[1]
manifest = JSON.parse(File.read(ARGV[2]))
limit = (ENV["EXAMPLE_TIMEOUT"] || "8").to_f

out = manifest.map do |item|
  id = item["file"]
  path = item["path"]
  begin
    text = File.read(path, mode: "rb").force_encoding("UTF-8")
    unless text.valid_encoding?
      next({ "file" => id, "status" => "skip", "reason" => "encoding" })
    end

    begin
      Timeout.timeout(limit) { artifact.parse(entry, text) }
      { "file" => id, "status" => "accept" }
    rescue Parsanol::ParseFailed => e
      { "file" => id, "status" => "reject", "reason" => e.class.name }
    rescue Timeout::Error
      { "file" => id, "status" => "timeout" }
    rescue SystemStackError
      # SystemStackError is an Exception, not a StandardError: without an
      # explicit rescue it kills the whole runner process.  The callers
      # raise RUBY_THREAD_VM_STACK_SIZE for deep parses; if one still
      # overflows, record it for this example only.
      { "file" => id, "status" => "skip", "reason" => "SystemStackError" }
    end
  rescue StandardError => e
    { "file" => id, "status" => "skip",
      "reason" => "#{e.class}: #{e.message}"[0, 120] }
  end
end

File.write(ARGV[3], JSON.generate(out))
