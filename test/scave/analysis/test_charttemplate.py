"""
Tests for omnetpp.scave.charttemplate.
"""

import sys
from omnetpp.scave.analysis import *
from omnetpp.scave.charttemplate import *
from omnetpp.scave.chartproperties import collect_property_info
from omnetpp.scave._version import __version__

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

templates = load_chart_templates()

# a chart created from a template has the same attributes as one created by the IDE
barchart = templates["barchart_mpl"]
check(barchart.result_types == "scalar", f"barchart_mpl result types: {barchart.result_types!r}")
check(barchart.description.startswith("<p>Plots scalar results as a bar chart"), "barchart_mpl description")
chart = barchart.create_chart()
check(chart.result_types == "scalar", f"result types of the chart: {chart.result_types!r}")
check(chart.created_with == "OMNeT++ " + __version__, f"createdWith of the chart: {chart.created_with!r}")

# result types are written in the IDE's order, and only known names are kept
template = ChartTemplate("t", "T", "MATPLOTLIB", None, "", [], {}, result_types="histogram,statistics,bogus")
check(template.create_chart().result_types == "statistics,histogram", "normalized result types")
template = ChartTemplate("t", "T", "MATPLOTLIB", None, "", [], {})
check(template.create_chart().result_types == "", "no result types")

# property metadata from the dialog pages
info = barchart.get_property_info()
check(list(info.keys()) == list(barchart.properties.keys()), "get_property_info() has the same properties, in the same order, as the template")
check(info["yaxis_log"].kind == "bool" and info["yaxis_log"].label == "Y axis: Logarithmic", "checkbox: kind and label with group title")
check(info["filter"].kind == "multiline" and info["filter"].syntax == "filter" and info["filter"].label == "Filter expression", "filter: kind, syntax, label")
check(info["legend_placement"].kind == "choice" and "upper right" in info["legend_placement"].choices, "read-only combo")
check(info["groups"].kind == "combo" and "$itervarnames" in info["groups"].choices, "editable combo with placeholder suggestions")
check(info["cycle_seed"].kind == "int" and (info["cycle_seed"].minimum, info["cycle_seed"].maximum) == (0, 1000000), "spinner with range")
check(info["simplify"].kind == "action", "push button")
check(info["title"].page == "Plot", "dialog page label")
# labels in a two-column grid where the labels are in the row above the controls
check(info["ordering_regex_list"].label.endswith("Primary ordering (one regex per line)"), f"label above a control: {info['ordering_regex_list'].label!r}")
check(info["secondary_ordering_regex_list"].label.endswith("Secondary ordering (one regex per line)"), "label above a control, second column")
check(info["matplotlibrc"].label is None, "a hint sentence is not a label")
histogram_info = templates["histogramchart_vectors_mpl"].get_property_info()
check(histogram_info["num_bins"].enabled_by == "use_constraints", "enabled_by")

def expect_invalid(property_info, value):
    try:
        property_info.validate(value)
        check(False, f"{property_info.key}={value!r} should be invalid")
    except ValueError:
        pass

info["yaxis_log"].validate("true")
expect_invalid(info["yaxis_log"], "yes")
info["cycle_seed"].validate("42")
expect_invalid(info["cycle_seed"], "x")
expect_invalid(info["cycle_seed"], "-1")
info["legend_placement"].validate("best")
expect_invalid(info["legend_placement"], "somewhere")
info["groups"].validate("anything")
expect_invalid(info["simplify"], "true")

# values the IDE writes are accepted
info["include_fields"].validate("") # an untouched checkbox without a default
linechart_info = templates["linechart_mpl"].get_property_info()
check(linechart_info["linewidth"].kind == "number" and linechart_info["linewidth"].maximum == 100.0, "a spinner with decimal digits")
linechart_info["linewidth"].validate("2.5")
expect_invalid(linechart_info["linewidth"], "abc")
expect_invalid(linechart_info["linewidth"], "101")
band_alpha = templates["scatterchart_itervars_mpl"].get_property_info()["band_alpha"]
check((band_alpha.minimum, band_alpha.maximum) == (0.0, 1.0), f"spinner limits scaled by the digits: {band_alpha.minimum}..{band_alpha.maximum}")
band_alpha.validate("0.5")

# an empty dialog page defines no properties
check(collect_property_info([DialogPage("EMPTY", "Empty", "")]) == {}, "empty dialog page")

# the properties of a chart can be described from its own dialog pages
chart_info = collect_property_info(chart.dialog_pages)
check(list(chart_info.keys()) == list(chart.properties.keys()), "collect_property_info() of a chart")

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
