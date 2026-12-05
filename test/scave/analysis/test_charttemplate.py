"""
Tests for omnetpp.scave.charttemplate.
"""

import sys
from omnetpp.scave.analysis import *
from omnetpp.scave.charttemplate import *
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

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
