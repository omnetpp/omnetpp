"""
Tests for counting result items with a filter (used by "opp_charttool check").
"""

import sys
import omnetpp.scave.impl.results_nativemodule as results_module
import omnetpp.scave.results as results

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

aloha = "../../../samples/resultfiles/aloha"
sca_files = results_module.expand_input_pattern(aloha + "/PureAlohaExperiment-*.sca")
check(len(sca_files) > 0 and all(f.endswith(".sca") for f in sca_files), "expand_input_pattern() of a glob pattern")
check(results_module.expand_input_pattern(aloha + "/nonexistent-*.sca") == [], "a pattern that matches nothing")
check(set(sca_files) <= set(results_module.expand_input_pattern(aloha)), "a directory stands for its .sca and .vec files")

results_module.set_inputs([aloha + "/PureAlohaExperiment-*.sca", aloha + "/PureAlohaExperiment-*.vec"])

counts = results_module.count_items("name =~ channelUtilization:last")
check(counts["scalar"] == len(results.get_scalars("name =~ channelUtilization:last")) and counts["scalar"] > 0, f"scalar count: {counts}")
check(counts["vector"] == 0 and counts["parameter"] == 0, f"other types: {counts}")

counts = results_module.count_items("*")
expected = {
    "parameter": len(results.get_parameters("*")),
    "scalar": len(results.get_scalars("*")),
    "vector": len(results.get_vectors("*")),
    "statistics": len(results.get_statistics("*")),
    "histogram": len(results.get_histograms("*")),
}
check(counts == expected, f"counts per type: {counts}, expected: {expected}")
check(sum(results_module.count_items("name =~ nonexistent").values()) == 0, "a filter that matches nothing")

# fields of statistics as scalars
fields_filter = "name =~ *:mean OR name =~ *:count"
with_fields = results_module.count_items(fields_filter, include_fields=True)["scalar"]
check(with_fields == len(results.get_scalars(fields_filter, include_fields=True)), f"scalar count with fields: {with_fields}")
check(with_fields > results_module.count_items(fields_filter)["scalar"], "fields are counted only with include_fields")

try:
    results_module.count_items("name =~ ((")
    check(False, "a syntax error in the filter should raise")
except RuntimeError as e:
    check("syntax error" in str(e), f"error message: {e}")

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
