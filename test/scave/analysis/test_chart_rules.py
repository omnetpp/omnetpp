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
from omnetpp.scave.analysis import Analysis, DialogPage, Workspace, format_counts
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

#
# Workspace: input patterns, and the project of a directory
#
os.makedirs(os.path.join(work, "ws", "proj", "res", "sub"))
os.makedirs(os.path.join(work, "ws", "proj", "anf"))
for name in ["a.sca", "b.sca", "a.vec"]:
    with open(os.path.join(work, "ws", "proj", "res", name), "w") as f:
        f.write("version 3\n")
proj_dir, anf_dir = os.path.join(work, "ws", "proj"), os.path.join(work, "ws", "proj", "anf")

workspace = Workspace(None, {"proj": proj_dir})
check([os.path.basename(f) for f in workspace.expand_input_pattern("../res/*.sca", anf_dir)] == ["a.sca", "b.sca"], "expand_input_pattern() of a relative pattern")
check(len(workspace.expand_input_pattern("/proj/res", anf_dir)) == 3, "expand_input_pattern() of a workspace path of a directory")
check(workspace.expand_input_pattern("../res/*.xyz", anf_dir) == [], "expand_input_pattern() that matches nothing")
try:
    workspace.expand_input_pattern("/nosuchproject/res", anf_dir)
    check(False, "expand_input_pattern() in an unknown project: no error")
except RuntimeError:
    pass

check(Workspace().find_enclosing_project(anf_dir, required=False) is None, "no project")
try:
    Workspace().find_enclosing_project(anf_dir)
    check(False, "no project, required: no error")
except RuntimeError as e:
    check("Could not find enclosing project" in str(e), f"no project, required: {e}")
check(Workspace(None, {"proj": proj_dir}).find_enclosing_project(anf_dir) == "proj", "a project whose location is known")
check(Workspace(None, {"other": work}).find_enclosing_project(anf_dir) == "other" and Workspace(None, {"other": os.path.join(work, "elsewhere")}).find_enclosing_project(anf_dir, required=False) is None,
      "a known location must contain the directory")
workspace = Workspace(os.path.join(work, "ws"))
check(workspace.find_enclosing_project(anf_dir) == "proj" and workspace.get_project_location("proj") == proj_dir, "the subdirectory of the workspace")
check(workspace.find_enclosing_project(os.path.join(work, "ws"), required=False) is None, "the workspace directory itself is in no project")
check(workspace.get_all_referenced_projects("proj", True) == ["proj"], "a project without a .project file references no projects")
with open(os.path.join(proj_dir, ".project"), "w") as f:
    f.write("<projectDescription><name>realname</name></projectDescription>\n")
check(Workspace(os.path.join(work, "ws")).find_enclosing_project(anf_dir) == "realname", "the .project file comes before the workspace directory")
check(Workspace(None, {"outer": work}).find_enclosing_project(anf_dir) == "realname", "a .project file deeper than the known location")
check(Workspace(None, {"mapped": proj_dir}).find_enclosing_project(anf_dir) == "mapped", "a known location as deep as the .project file")
os.unlink(os.path.join(proj_dir, ".project"))

#
# check_inputs(), check_chart()
#
aloha = os.path.abspath("../../../samples/resultfiles/aloha")
workspace = Workspace(None, {"aloha": aloha})
analysis = Analysis(inputs=["/aloha/PureAlohaExperiment-*.sca", "nothing/*.sca", "/nosuchproject/x.sca"])
old_dir = os.getcwd()

def check_chart_refused(what, analysis=analysis):
    try:
        analysis.check_chart(templates["barchart_mpl"].create_chart(name="C"))
        check(False, f"check_chart() {what}: no error")
    except RuntimeError as e:
        check("check_inputs() of this analysis must be called first" in str(e), f"check_chart() {what}: {e}")

check_chart_refused("before check_inputs()")
input_results = analysis.check_inputs(work, workspace)
check(os.getcwd() == old_dir, "check_inputs() restores the current directory")
(r1, n1), (r2, n2), (r3, n3) = input_results
check(n1 > 0 and r1.summary == f"{n1} result file(s)" and r1.findings == [], f"check_inputs(): a matching input: {r1}")
check(n2 == 0 and [(f.level, f.code) for f in r2.findings] == [("warning", "no_matching_files")], f"check_inputs(): an input that matches nothing: {r2}")
check(n3 is None and [(f.level, f.code) for f in r3.findings] == [("error", "unresolved_input")] and r3.findings[0].message.startswith("cannot resolve the workspace path: "), f"check_inputs(): an unresolved input: {r3}")

def check_bar_chart(filter, **props):
    chart = templates["barchart_mpl"].create_chart(name="C", props={"filter": filter})
    chart.properties.update(props) # may also be ones that the template does not define
    result, counts = analysis.check_chart(chart, templates)
    return result, counts, [(f.level, f.code) for f in result.findings]

result, counts, findings = check_bar_chart("name =~ channelUtilization:last")
check(findings == [] and counts["scalar"] > 0 and result.summary == f"the filter matches {format_counts({'scalar': counts['scalar']})}", f"check_chart(): a good chart: {result}")
result, counts, findings = check_bar_chart("name =~ nonexistent")
check(findings == [("warning", "no_results")] and sum(counts.values()) == 0, f"check_chart(): a filter that matches nothing: {result}")
result, counts, findings = check_bar_chart("name =~ (")
check(findings == [("error", "invalid_filter")] and counts is None, f"check_chart(): an invalid filter: {result}")
result, counts, findings = check_bar_chart("type =~ histogram")
check(findings == [("warning", "no_plotted_results")], f"check_chart(): only results that the chart does not plot: {result}")
result, counts, findings = check_bar_chart("name =~ channelUtilization:last", yaxis_log="yes", custom="1")
check(findings == [("warning", "invalid_property_value"), ("note", "undefined_property")], f"check_chart(): property findings: {result}")
chart = templates["barchart_mpl"].create_chart(name="C", props={"filter": "name =~ channelUtilization:last"})
chart.template = "no_such_template"
check([f.code for f in analysis.check_chart(chart, templates)[0].findings] == ["template_missing"] and analysis.check_chart(chart)[0].findings == [], "check_chart(): a missing template is found only if the templates are given")
del chart.properties["filter"]
result, counts = analysis.check_chart(chart)
check(counts is None and result.summary.startswith("no filter property"), f"check_chart(): a chart without a filter: {result}")

# check_chart() refuses to count results in inputs that are not those of its analysis
analysis.inputs.append("more/*.sca")
check_chart_refused("after the inputs changed")
analysis.inputs.pop()
analysis.check_chart(chart)
Analysis(inputs=[]).check_inputs(work, workspace)
check_chart_refused("after check_inputs() of another analysis")
analysis.check_inputs(work, workspace)
analysis.check_chart(chart)
runnable = Analysis(inputs=["/aloha/PureAlohaExperiment-*.sca"])
runnable.check_inputs(work, workspace)
runnable.check_chart(chart)
runnable.run_chart(templates["barchart_mpl"].create_chart(name="R", props={"filter": "name =~ channelUtilization:last"}), work, workspace, suppress_print=True)
check_chart_refused("after run_chart()", runnable)

check(format_counts({"scalar": 1, "vector": 2, "histogram": 0}) == "1 scalar, 2 vectors", "format_counts()")

shutil.rmtree(work)

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
