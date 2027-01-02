# frozen_string_literal: true

# The parsanol compiler train a PARG grammar is tested with in CI
# (.github/workflows/parg-conformance.yml):
#
#   ~  (outside string literals)  the continuation-viability predicate,
#                                  parsed from the 1.8.42 train
#                                  (parsanol-rs#1210, parsanol-ruby#816)
#   tokens { ... }                the lexer token layer, parsed from the
#                                  1.8.33.1 train (parsanol-ruby#800)
#   otherwise                     the base train (PARSANOL_VERSION; the
#                                 guard-lowered registry, 1.8.46.0 in CI
#                                 since the 1.8.18.3 platform gems cap at
#                                 Ruby < 4.1)
#
# Prints the version string from the PARSANOL_*_VERSION environment.
src = File.read(ARGV.fetch(0))
unquoted = src.gsub(/"(?:[^"\\]|\\.)*"/m, "")
if unquoted.include?("~")
  puts ENV.fetch("PARSANOL_VIABLE_VERSION")
elsif src.match?(/^  tokens \{/)
  puts ENV.fetch("PARSANOL_TOKEN_LAYER_VERSION")
else
  puts ENV.fetch("PARSANOL_VERSION")
end
