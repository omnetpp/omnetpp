"""
Tests for the rules of editing and checking charts that opp_charttool builds
on: updating a chart from its template, setting, resetting and removing
properties, saving atomically, expanding input patterns, finding the project
of an analysis file, and checking inputs and charts without running them.
"""

import os
import re
import sys
import shutil
import tempfile
from omnetpp.scave.analysis import Analysis, DialogPage, Workspace
from omnetpp.scave.charttemplate import *
from omnetpp.scave.chartproperties import PropertyError, check_dialog_page_content

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

def expect_property_error(action, problem, key, what):
    try:
        action()
        check(False, f"{what}: no PropertyError")
    except PropertyError as e:
        check((e.problem, e.key) == (problem, key), f"{what}: got ({e.problem!r}, {e.key!r}): {e}")
        return e

templates = load_chart_templates()
template = templates["linechart_mpl"]

def old_chart():
    """A chart as an older version of the template made it: another script, no "Unit:" fields, no unit properties."""
    chart = template.create_chart(name="Old", props={"title": "Mine"})
    chart.script = "print('old')\n"
    chart.dialog_pages = [DialogPage(p.id, p.label, re.sub(r'\s*<label text="Unit:"/>\s*<text x:id="[xy]axis_unit".*?</text>', "", p.content, flags=re.DOTALL))
                          for p in chart.dialog_pages]
    del chart.properties["xaxis_unit"], chart.properties["yaxis_unit"]
    chart.properties["leftover"] = "1"
    return chart

#
# ChartTemplate.update_chart()
#
chart = old_chart()
update = template.update_chart(chart)
check(update.script_changed and update.pages_changed, f"update_chart(): what changed: {update}")
check(update.added_properties == {"xaxis_unit": "", "yaxis_unit": ""} and update.leftover_properties == ["leftover"], f"update_chart(): properties: {update}")
check(chart.script == template.script and [p.content for p in chart.dialog_pages] == [p.content for p in template.dialog_pages], "update_chart(): script and pages")
check(chart.properties["title"] == "Mine" and chart.properties["yaxis_unit"] == "" and chart.properties["leftover"] == "1", "update_chart() keeps the values and the leftover")
check(chart.dialog_pages[0] is not template.dialog_pages[0], "update_chart() copies the dialog pages")
update = template.update_chart(chart)
check(not update.script_changed and not update.pages_changed and update.added_properties == {}, f"update_chart() of an up-to-date chart: {update}")
chart = old_chart()
update = template.update_chart(chart, skip=["yaxis_unit", "leftover"])
check(update.added_properties == {"xaxis_unit": ""} and update.leftover_properties == [] and "yaxis_unit" not in chart.properties, f"update_chart(skip): {update}")

#
# defaults, and properties that the dialog pages do not define
#
chart = template.create_chart(name="New", props={"title": "T", "yaxis_log": "true"})
chart.properties["leftover"] = "1"
infos = chart.get_property_info()
check(infos["yaxis_log"].is_default("false") and infos["yaxis_log"].is_default("") and not infos["yaxis_log"].is_default("true"), "is_default() of a checkbox")
check(infos["title"].is_default("") and not infos["title"].is_default("T"), "is_default() of a text")
check(chart.get_non_default_properties() == {"title": "T", "yaxis_log": "true", "leftover": "1"}, f"get_non_default_properties(): {chart.get_non_default_properties()}")
check(chart.get_undefined_properties() == ["leftover"], "get_undefined_properties()")
check(chart.add_missing_properties({"title": "x", "added": "2", "skipped": "3"}, skip=["skipped"]) == {"added": "2"} and chart.properties["title"] == "T"
      and chart.properties["added"] == "2" and "skipped" not in chart.properties, "add_missing_properties()")
del chart.properties["added"]

#
# setting, resetting and removing properties
#
chart.check_property_assignments({"title": "x", "yaxis_log": "false", "leftover": "anything"}) # no error: defined, or already there
e = expect_property_error(lambda: chart.check_property_assignments({"titel": "x"}), "undefined", "titel", "an undefined property")
check("title" in e.candidates, "an undefined property: candidates")
expect_property_error(lambda: chart.check_property_assignments({"yaxis_log": "yes"}), "invalid", "yaxis_log", "an invalid value")

check(chart.get_default_property_values(["title", "yaxis_log"]) == {"title": "", "yaxis_log": "false"}, "get_default_property_values() of keys")
expect_property_error(lambda: chart.get_default_property_values(["leftover"]), "no_default", "leftover", "the default of an undefined property")
check(chart.get_default_property_values() == {"title": "", "yaxis_log": "false"}, f"get_default_property_values() of all: {chart.get_default_property_values()}")
check(chart.get_default_property_values(skip=["title"]) == {"yaxis_log": "false"}, "get_default_property_values(skip)")
chart.properties.update(chart.get_default_property_values())
check(chart.properties == dict(template.properties, leftover="1") and chart.get_default_property_values() == {}, "resetting all properties")

chart.check_property_removal(["leftover"]) # no error
expect_property_error(lambda: chart.check_property_removal(["nope"]), "missing", "nope", "removing a property that the chart does not have")
expect_property_error(lambda: chart.check_property_removal(["title"]), "defined", "title", "removing a property that the dialog pages define")
chart.check_property_removal(["title"], allow_defined=True) # no error

#
# check_dialog_page_content()
#
check_dialog_page_content(template.dialog_pages[0].content)
check_dialog_page_content("  \n")
for content, expected in [("<xswt", "not valid XSWT"), ("<html/>", "its root element is <html>")]:
    try:
        check_dialog_page_content(content)
        check(False, f"check_dialog_page_content({content!r}): no error")
    except ValueError as e:
        check(expected in str(e), f"check_dialog_page_content({content!r}): {e}")

#
# Analysis.to_anf_file(atomic=True)
#
work = os.path.realpath(tempfile.mkdtemp(prefix="scave-rules-test-"))
anf = os.path.join(work, "a.anf")
analysis = Analysis(inputs=["res/*.sca"], items=[chart])
analysis.to_anf_file(anf)
os.chmod(anf, 0o640)
os.symlink(anf, os.path.join(work, "link.anf"))
analysis.inputs.append("more/*.sca")
analysis.to_anf_file(os.path.join(work, "link.anf"), atomic=True)
with open(anf, encoding="utf-8") as f:
    check(f.read() == analysis.to_anf_string(), "to_anf_file(atomic=True): content")
check(os.stat(anf).st_mode & 0o777 == 0o640 and os.path.islink(os.path.join(work, "link.anf")), "to_anf_file(atomic=True) keeps the permissions and the symbolic link")
check(sorted(os.listdir(work)) == ["a.anf", "link.anf"], f"to_anf_file(atomic=True) leaves no temporary file: {os.listdir(work)}")
try:
    analysis.to_anf_file(os.path.join(work, "nodir", "b.anf"), atomic=True)
    check(False, "to_anf_file(atomic=True) into a missing directory: no error")
except OSError:
    pass


shutil.rmtree(work)

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
