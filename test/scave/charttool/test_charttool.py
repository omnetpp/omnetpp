"""
Tests for the opp_charttool command line tool. Runs opp_charttool (from the
PATH) in the "work" directory, and checks its output and the files it writes.
"""

import os
import sys
import json
import re
from omnetpp.scave.analysis import Analysis
import shutil
import subprocess
from omnetpp.scave.charttemplate import load_chart_templates

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
WORK_DIR = os.path.join(THIS_DIR, "work")
RESULTFILES_DIR = os.path.abspath(os.path.join(THIS_DIR, "../../../samples/resultfiles"))

def charttool(*args, input=None, cwd=WORK_DIR):
    """Runs opp_charttool, and returns the CompletedProcess (returncode, stdout, stderr)."""
    return subprocess.run(["opp_charttool", *args], capture_output=True, text=True, input=input, cwd=cwd,
                          env=dict(os.environ, MPLBACKEND="Agg"))

def expect_ok(result, what):
    check(result.returncode == 0, f"{what}: exit code {result.returncode}, stderr: {result.stderr}")
    return result

def expect_error(result, expected_text, what):
    check(result.returncode == 1, f"{what}: expected exit code 1, got {result.returncode}")
    check(expected_text in result.stderr, f"{what}: expected {expected_text!r} in stderr, got: {result.stderr}")
    return result

shutil.rmtree(WORK_DIR, ignore_errors=True)
os.makedirs(WORK_DIR)

def make_fixture(anf_file):
    """
    Writes an analysis file with folders, using the aloha results:
    c1, F1 [c2, F2 [c3]], c4. Returns the analysis.
    """
    from omnetpp.scave.analysis import Analysis, Folder
    from omnetpp.scave.charttemplate import load_chart_templates
    templates = load_chart_templates()
    def chart(name, template="barchart_mpl", **props):
        return templates[template].create_chart(name=name, props=props)
    c1 = chart("Utilization", filter="name =~ channelUtilization:last", groups="iaMean", series="numHosts")
    c2 = chart("Collisions", filter="name =~ collidedFrames:last", groups="iaMean", series="numHosts")
    c3 = chart("Nothing", filter="name =~ nonexistent")
    c4 = chart("Radio states", template="linechart_mpl", filter="name =~ radioState:vector")
    f2 = Folder(name="Inner", items=[c3])
    f1 = Folder(name="Outer", items=[c2, f2])
    analysis = Analysis(inputs=[os.path.relpath(os.path.join(RESULTFILES_DIR, "aloha/PureAlohaExperiment-*.sca"), os.path.dirname(anf_file)),
                                os.path.relpath(os.path.join(RESULTFILES_DIR, "aloha/PureAlohaExperiment-*.vec"), os.path.dirname(anf_file))],
                        items=[c1, f1, c4])
    analysis.to_anf_file(anf_file)
    return analysis

def ids_of(analysis):
    """Returns the IDs of c1, F1, c2, F2, c3, c4 in the fixture."""
    return [item.id for item in analysis.collect_items()]

#
# chart selection
#
aloha_anf = os.path.join(RESULTFILES_DIR, "PureAlohaExperiment.anf")
expect_error(charttool("info", aloha_anf, "0", "nonexistent"), 'String "nonexistent" does not occur', "a name substring that matches nothing, after one that matches")
r = expect_ok(charttool("info", aloha_anf, "-i", "0", "3"), "chart selectors after an option")
check("2 of 6 charts selected" in r.stdout, f"chart selectors after an option: {r.stdout}")

fixture = make_fixture(os.path.join(WORK_DIR, "fixture.anf"))
c1, f1, c2, f2, c3, c4 = ids_of(fixture)

#
# info
#
r = expect_ok(charttool("info", "fixture.anf"), "info")
check(f'\t0\tid={c1}\tMATPLOTLIB\tbarchart_mpl\t"Utilization"' in r.stdout, f"info shows index, ID, type, template, path: {r.stdout}")
check(f'\t-\tid={f2}\tFOLDER\t-\t"Outer / Inner"' in r.stdout, "info shows folders")
check(f'\t2\tid={c3}\tMATPLOTLIB\tbarchart_mpl\t"Outer / Inner / Nothing"' in r.stdout, "info shows charts in folders with their paths")

r = expect_ok(charttool("info", "fixture.anf", "--id", f"{c4},{f1}"), "info --id")
check("2 of 6 items selected" in r.stdout and f"id={c4}" in r.stdout and f"id={f1}" in r.stdout and f"id={c2}" not in r.stdout, f"info --id selects charts and folders: {r.stdout}")
expect_error(charttool("info", "fixture.anf", "--id", "12345678"), "No chart or folder with ID 12345678", "info --id with an unknown ID")

r = expect_ok(charttool("info", "fixture.anf", "--json"), "info --json")
info = json.loads(r.stdout)
check(info["inputs"] == fixture.inputs, "info --json: inputs")
check([i["id"] for i in info["items"]] == [c1, f1, c2, f2, c3, c4], "info --json: items in document order")
check(info["items"][4] == {"kind": "chart", "id": c3, "name": "Nothing", "path": ["Outer", "Inner", "Nothing"], "folder_id": f2,
                           "index": 2, "type": "MATPLOTLIB", "template": "barchart_mpl"}, f"info --json: a chart: {info['items'][4]}")
check(info["items"][1] == {"kind": "folder", "id": f1, "name": "Outer", "path": ["Outer"], "folder_id": None}, f"info --json: a folder: {info['items'][1]}")

# a folder selected for running/exporting stands for the charts in it
# ("Nothing" fails because its filter selects nothing)
r = charttool("dataexport", "fixture.anf", "--id", f1, "-d", "export")
check(r.stdout.count("Exporting") == 2 and '"Collisions"' in r.stdout and '"Nothing"' in r.stdout, f"dataexport of a folder exports its charts: {r.stdout}")
check(os.path.isfile(os.path.join(WORK_DIR, "export", "Collisions.csv")), "dataexport --id FOLDER: exported file")
# an empty folder does not stand for all charts
shutil.copy(os.path.join(WORK_DIR, "fixture.anf"), os.path.join(WORK_DIR, "empty_folder.anf"))
empty_folder = json.loads(expect_ok(charttool("mkfolder", "empty_folder.anf", "Empty", "--json"), "mkfolder").stdout)["changes"][0]["id"]
r = expect_error(charttool("dataexport", "empty_folder.anf", "--id", empty_folder, "-d", "export_empty"), "The selected folders contain no charts", "dataexport of an empty folder")
check("Exporting" not in r.stdout and not os.path.exists(os.path.join(WORK_DIR, "export_empty")), f"dataexport of an empty folder exports nothing: {r.stdout}")

#
# show
#
r = expect_ok(charttool("show", "fixture.anf", "--id", c1), "show")
check(f'chart id={c1} "Utilization"\n    path: "Utilization"\n    index: 0\n    type: MATPLOTLIB\n    template: barchart_mpl (script matches, dialog pages match)\n' in r.stdout, f"show: header: {r.stdout}")
check('    properties that differ from their defaults:\n        filter = "name =~ channelUtilization:last"\n        groups = "iaMean"\n        series = "numHosts"\n' == r.stdout[r.stdout.index("    properties"):], f"show: non-default properties: {r.stdout}")
r = expect_ok(charttool("show", "fixture.anf", "--id", c1, "--all-props"), "show --all-props")
check('        legend_placement = "upper right"' in r.stdout, "show --all-props")
r = expect_ok(charttool("show", "fixture.anf", "--id", f1), "show FOLDER")
check(f'folder id={f1} "Outer"\n    path: "Outer"\n    contents: chart id={c2} "Collisions", folder id={f2} "Inner"\n' == r.stdout, f"show FOLDER: {r.stdout}")
r = expect_ok(charttool("show", "fixture.anf", "--id", c1, "--prop", "filter"), "show --prop")
check(r.stdout == "name =~ channelUtilization:last\n", f"show --prop prints the raw value: {r.stdout!r}")
r = expect_ok(charttool("show", "fixture.anf", "--id", c1, "--script"), "show --script")
check(r.stdout == fixture.collect_charts()[0].script, "show --script prints the script exactly")
r = expect_ok(charttool("show", "fixture.anf", "--id", f"{c1},{f2}", "--json"), "show --json")
shown = json.loads(r.stdout)
check(shown[0]["properties"] == {"filter": "name =~ channelUtilization:last", "groups": "iaMean", "series": "numHosts"} and shown[0]["result_types"] == "scalar", f"show --json: chart: {shown[0]}")
check(shown[1]["kind"] == "folder" and shown[1]["items"] == [f'chart id={c3} "Nothing"'], f"show --json: folder: {shown[1]}")
expect_error(charttool("show", "fixture.anf"), '"show" needs a selection', "show without a selection")
# options cannot be abbreviated: "--all-p" must not mean "--all-props"
r = charttool("show", "fixture.anf", "0", "--all-p")
check(r.returncode == 2 and "unrecognized arguments: --all-p" in r.stderr, f"show --all-p: exit code {r.returncode}, stderr: {r.stderr}")
# IDs as plain arguments, in the form that "info" prints them: id=ID; also for folders, and mixed with other selectors
ids = [c.id for c in fixture.collect_charts()]
folder_id = fixture.collect_folders()[0].id
r = expect_ok(charttool("show", "fixture.anf", f"id={ids[1]}", "0", f"id={folder_id}", "--id", ids[2], "--json"), "show id=ID")
check([e["id"] for e in json.loads(r.stdout)] == [ids[0], ids[2], ids[1], folder_id], f"show id=ID: {[e['id'] for e in json.loads(r.stdout)]}")
expect_error(charttool("show", "fixture.anf", "id=99999"), "No chart or folder with ID 99999", "show id= with an unknown ID")
expect_error(charttool("show", "fixture.anf", "id="), "an ID is expected after 'id='", "show id= without an ID")
expect_error(charttool("show", "fixture.anf", "--all", f"id={ids[0]}"), "--all cannot be combined with other selectors", "show --all id=ID")
# -i and -n can be repeated, and used together
names = [c.name for c in fixture.collect_charts()]
r = expect_ok(charttool("show", "fixture.anf", "-n", names[3], "-i", "0", "-n", names[2], "-i", "1", "--json"), "show with -i and -n repeated")
check([e["id"] for e in json.loads(r.stdout)] == [ids[0], ids[1], ids[3], ids[2]], f"show with -i and -n repeated: {[e['id'] for e in json.loads(r.stdout)]}")
# the general options (-g, -v, -l) are accepted before the command, too; also with the default command
plain = expect_ok(charttool("info", "fixture.anf"), "info").stdout
for args in [["-v", "info", "fixture.anf"], ["-g", "-l", "DEBUG", "info", "fixture.anf"], ["--log-level=INFO", "-v", "fixture.anf"], ["info", "fixture.anf", "-v", "-l", "ERROR"]]:
    check(expect_ok(charttool(*args), f"general options: {args}").stdout == plain, f"general options: {args}")
r = expect_ok(charttool("-v", "templates"), "-v templates")
check(r.stdout.startswith("Loading from: ") and r.stdout == expect_ok(charttool("templates", "-v"), "templates -v").stdout, "-v before the command is the same as after it")
r = charttool("-x", "info", "fixture.anf")
check(r.returncode == 2 and "-x" in r.stderr, f"an unknown option before the command: exit code {r.returncode}, stderr: {r.stderr}")
# an unknown command
expect_error(charttool("sho", "fixture.anf"), "Unknown command 'sho'; did you mean 'show'? (see opp_charttool -h)", "an unknown command")
expect_error(charttool("-v", "frobnicate"), "Unknown command 'frobnicate' (see opp_charttool -h)", "an unknown command after a general option")
r = charttool("-h")
check(r.returncode == 0 and "None" not in r.stdout and "imageexport" in r.stdout, f"-h: {r.stdout}")
# --all is accepted by all commands that select charts
r = expect_ok(charttool("show", "fixture.anf", "--all", "--json"), "show --all")
check([e["id"] for e in json.loads(r.stdout)] == [c.id for c in fixture.collect_charts()], "show --all shows all charts")
check(expect_ok(charttool("info", "fixture.anf", "--all"), "info --all").stdout == expect_ok(charttool("info", "fixture.anf"), "info").stdout, "info --all is the same as info")
expect_error(charttool("show", "fixture.anf", "--all", "0"), "--all cannot be combined with other selectors", "show --all with a selector")
expect_error(charttool("info", "fixture.anf", "--all", "--id", fixture.collect_charts()[0].id), "--all cannot be combined with other selectors", "info --all --id")
expect_error(charttool("show", "fixture.anf", "0", "1", "--script"), "--script needs exactly one chart", "show --script with two charts")
expect_error(charttool("show", "fixture.anf", "0", "--prop", "filtr"), "did you mean 'filter'", "show --prop with a mistyped key")
# properties that the dialog pages do not define are listed apart: they have no default to differ from
undef_chart = load_chart_templates()["barchart_mpl"].create_chart(name="Undef", props={"title": "T"})
undef_chart.properties["leftover"] = "false"
Analysis(items=[undef_chart]).to_anf_file(os.path.join(WORK_DIR, "undef.anf"))
r = expect_ok(charttool("show", "undef.anf", "0"), "show a chart with an undefined property")
check(r.stdout.endswith('    properties that differ from their defaults:\n        title = "T"\n    properties that the dialog pages do not define:\n        leftover = "false"\n'), f"show a chart with an undefined property: {r.stdout!r}")
r = expect_ok(charttool("show", "undef.anf", "0", "--all-props"), "show --all-props with an undefined property")
check(r.stdout.endswith('    properties that the dialog pages do not define:\n        leftover = "false"\n') and r.stdout.count("leftover") == 1, f"show --all-props with an undefined property: {r.stdout[-300:]!r}")
entry = json.loads(expect_ok(charttool("show", "undef.anf", "0", "--json"), "show --json with an undefined property").stdout)[0]
check(entry["properties"] == {"title": "T", "leftover": "false"} and entry["undefined_properties"] == ["leftover"], f"show --json with an undefined property: {entry}")

# several --prop options: "KEY = VALUE" lines, in the order given
r = expect_ok(charttool("show", "fixture.anf", "0", "--prop", "title", "--prop", "filter"), "show with two --prop options")
chart0 = fixture.collect_charts()[0]
check(r.stdout == f'title = {json.dumps(chart0.properties["title"])}\nfilter = {json.dumps(chart0.properties["filter"])}\n', f"show with two --prop options: {r.stdout!r}")
r = expect_ok(charttool("show", "fixture.anf", "0", "--prop", "title", "--prop", "filter", "--json"), "show with two --prop options, --json")
check(json.loads(r.stdout)[0]["properties"] == {"title": chart0.properties["title"], "filter": chart0.properties["filter"]}, f"show with two --prop options, --json: {r.stdout}")
expect_error(charttool("show", "fixture.anf", "0", "--prop", "title", "--prop", "filtr"), "did you mean 'filter'", "show with two --prop options, one mistyped")
# dialog pages
barchart_template = load_chart_templates()["barchart_mpl"]
r = expect_ok(charttool("show", "fixture.anf", "--id", c1), "show")
check('    dialog pages: INPUT "Input", BARS "Bars", CONFINT "Confidence Interval", PLOT "Plot", ' in r.stdout, f"show lists the dialog pages: {r.stdout}")
r = expect_ok(charttool("show", "fixture.anf", "--id", c1, "--page", "PLOT"), "show --page")
check(r.stdout == [p for p in barchart_template.dialog_pages if p.id == "PLOT"][0].content, "show --page prints the content exactly")
check(expect_ok(charttool("show", "fixture.anf", "--id", c1, "--page", "plot"), "show --page in lowercase").stdout == r.stdout, "show --page: the ID is case insensitive")
r = expect_ok(charttool("show", "fixture.anf", "--id", c1, "--page", "PLOT", "--json"), "show --page --json")
entry = json.loads(r.stdout)[0]
check(entry["dialog_pages"][0] == {"id": "INPUT", "label": "Input"} and entry["page"]["id"] == "PLOT" and entry["page"]["label"] == "Plot", f"show --page --json: {entry['dialog_pages']}, {entry.get('page', {}).get('id')}")
expect_error(charttool("show", "fixture.anf", "--id", c1, "--page", "PLT"), "has no dialog page 'PLT'; its dialog pages: INPUT \"Input\",", "show --page of a missing page")
expect_error(charttool("show", "fixture.anf", "--id", c1, "--page", "PLOT", "--script"), "--script and --page cannot be used together", "show --page --script")
expect_error(charttool("show", "fixture.anf", "--id", f1, "--page", "PLOT"), "--page needs exactly one chart", "show --page of a folder")
# the values the IDE stores for an untouched checkbox ("false" instead of "") and for a push button are defaults
shutil.copy(os.path.join(WORK_DIR, "fixture.anf"), os.path.join(WORK_DIR, "defaults.anf"))
expect_ok(charttool("set", "defaults.anf", "--id", c1, "-D", "include_fields=false", "-D", "simplify=false", "-D", "legend_show=", "--no-check"), "set values as the IDE stores them")
r = expect_ok(charttool("show", "defaults.anf", "--id", c1, "--json"), "show non-default values")
check(json.loads(r.stdout)[0]["properties"] == {"filter": "name =~ channelUtilization:last", "groups": "iaMean", "series": "numHosts", "legend_show": ""},
      f"show: an unchecked checkbox and a push button are not listed, a checkbox whose default is true is: {r.stdout}")

#
# new; add --input, remove --input
#
def read(file):
    with open(os.path.join(WORK_DIR, file), encoding="utf-8") as f:
        return f.read()

def inputs_of(file):
    return json.loads(expect_ok(charttool("info", file, "--json"), "info --json").stdout)["inputs"]

r = expect_ok(charttool("new", "new.anf", "--input", "results/*.sca", "--input", "results/*.vec"), "new")
check(r.stdout == 'Created "new.anf" with 2 input(s)\n    input "results/*.sca": warning: matches no result files\n    input "results/*.vec": warning: matches no result files\n', f"new: output: {r.stdout!r}")
check(read("new.anf") == """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<analysis version="2">
    <inputs>
        <input pattern="results/*.sca"/>
        <input pattern="results/*.vec"/>
    </inputs>
    <charts/>
</analysis>
""", "new: file content")
expect_error(charttool("new", "new.anf"), "already exists; use --force", "new on an existing file")
expect_ok(charttool("new", "new.anf", "--force", "--input", "x.sca"), "new --force")
check(inputs_of("new.anf") == ["x.sca"], "new --no-check overwrites")

os.chmod(os.path.join(WORK_DIR, "new.anf"), 0o640)
r = expect_ok(charttool("add", "new.anf", "--input", "y.sca", "--input", "x.sca"), "add --input")
check(r.stdout == 'Added input "y.sca" (warning: matches no result files)\nInput "x.sca" is already there\n', f"add --input: output: {r.stdout!r}")
check(inputs_of("new.anf") == ["x.sca", "y.sca"], "add --input appends")
check(os.stat(os.path.join(WORK_DIR, "new.anf")).st_mode & 0o777 == 0o640, "editing keeps the file permissions")
check(not [f for f in os.listdir(WORK_DIR) if f.endswith(".tmp")], "no temporary files left behind")
r = expect_ok(charttool("add", "new.anf", "--input", "y.sca", "--json"), "add --input of an existing input")
check(json.loads(r.stdout) == {"file": "new.anf", "changes": [{"action": "unchanged", "pattern": "y.sca"}]}, f"add --input --json: {r.stdout}")
r = expect_ok(charttool("remove", "new.anf", "--input", "x.sca", "--json"), "remove --input")
check(json.loads(r.stdout) == {"file": "new.anf", "changes": [{"action": "remove_input", "pattern": "x.sca"}]}, f"remove --input --json: {r.stdout}")
check(inputs_of("new.anf") == ["y.sca"], "remove --input: file")
expect_ok(charttool("add", "new.anf", "--input", "x.sca"), "add --input")
before = read("new.anf")
expect_error(charttool("remove", "new.anf", "--input", "x.sca", "--input", "nope.sca"), 'has no input "nope.sca"', "remove --input of a missing input")
check(read("new.anf") == before, "nothing is written on error")
expect_error(charttool("add", "new.anf", "barchart_mpl", "--input", "z.sca", "-D", "title=x"), "TEMPLATE_ID, -D cannot be used together with --input", "add --input with chart options")
expect_error(charttool("remove", "new.anf", "0", "--input", "x.sca"), "chart selectors cannot be used together with --input", "remove --input with a chart selector")
expect_error(charttool("add", "new.anf"), '"add" needs a chart template ID', "add without a template or --input")
check(read("new.anf") == before, "nothing is written on error")
expect_ok(charttool("add", "new.anf", "--input", "z.sca", "-o", "other.anf"), "add --input -o")
check(read("new.anf") == before and "z.sca" in read("other.anf"), "-o writes another file and leaves the original unchanged")

# the commands that add inputs report how many result files each matches; matching none is not an error
os.makedirs(os.path.join(WORK_DIR, "res", "sub"))
for name in ["a.sca", "b.sca", "a.vec", os.path.join("sub", "c.sca")]:
    with open(os.path.join(WORK_DIR, "res", name), "w") as f:
        f.write("version 3\n")
r = expect_ok(charttool("new", "matched.anf", "--input", "res/*.sca", "--input", "res", "--input", "/nosuchproject/x.sca", "--json"), "new: matched files")
check(json.loads(r.stdout)["changes"] == [{"action": "create", "inputs": ["res/*.sca", "res", "/nosuchproject/x.sca"], "matched_files": [2, 3, None]}], f"new: matched files: {r.stdout}")
r = expect_ok(charttool("add", "matched.anf", "--input", "res/sub/*.sca", "--input", "/nosuchproject/y.sca", "--input", "/proj/sub/*.sca", "-p", "/proj=res"), "add --input: matched files")
check(r.stdout == 'Added input "res/sub/*.sca" (matches 1 result file(s))\n'
                  'Added input "/nosuchproject/y.sca" (not checked: project \'nosuchproject\' not found (see -p and -w))\n'
                  'Added input "/proj/sub/*.sca" (matches 1 result file(s))\n', f"add --input: matched files: {r.stdout!r}")
# the count does not depend on the current directory: patterns are relative to the analysis file
r = expect_ok(charttool("add", os.path.join("..", "matched.anf"), "--input", "res/a.*", "--dry-run", cwd=os.path.join(WORK_DIR, "res")), "add --input from another directory")
check('Added input "res/a.*" (matches 2 result file(s))' in r.stdout, f"add --input from another directory: {r.stdout!r}")

# set --inputs replaces all inputs
r = expect_ok(charttool("set", "matched.anf", "--inputs", "res", "--inputs", "res/*.vec"), "set --inputs")
check(r.stdout == 'Removed input "res/*.sca"\nRemoved input "/nosuchproject/x.sca"\nRemoved input "res/sub/*.sca"\nRemoved input "/nosuchproject/y.sca"\nRemoved input "/proj/sub/*.sca"\n'
                  'Added input "res/*.vec" (matches 1 result file(s))\n', f"set --inputs: output: {r.stdout!r}")
check(inputs_of("matched.anf") == ["res", "res/*.vec"], "set --inputs: file")
r = expect_ok(charttool("set", "matched.anf", "--inputs", "res", "--inputs", "res/*.vec", "--json"), "set --inputs with the same inputs")
check(json.loads(r.stdout)["changes"] == [{"action": "unchanged"}], f"set --inputs with the same inputs: {r.stdout}")
r = expect_ok(charttool("set", "matched.anf", "--inputs", "res/*.vec", "--inputs", "res"), "set --inputs in another order")
check(r.stdout == "Changed the order of the inputs\n" and inputs_of("matched.anf") == ["res/*.vec", "res"], f"set --inputs in another order: {r.stdout!r}")
before = read("matched.anf")
expect_error(charttool("set", "matched.anf", "--inputs", "res", "--all", "-D", "title=x"), "--all, -D cannot be used together with --inputs", "set --inputs with chart options")
check(read("matched.anf") == before, "nothing is written on error")

#
# templates
#
r = expect_ok(charttool("templates"), "templates")
check('barchart_mpl: "Bar Chart with Matplotlib" (MATPLOTLIB)' in r.stdout, "templates lists the templates")
r = expect_ok(charttool("templates", "--json"), "templates --json")
templates = json.loads(r.stdout)
barchart = [t for t in templates if t["id"] == "barchart_mpl"][0]
check(barchart["result_types"] == "scalar" and barchart["description"].startswith("Plots scalar results as a bar chart") and "<" not in barchart["description"], f"templates --json: {barchart}")
r = expect_ok(charttool("templates", "--json", "--properties"), "templates --json --properties")
check([t for t in json.loads(r.stdout) if t["id"] == "barchart_mpl"][0]["properties"]["legend_placement"] == "upper right", "templates --json --properties")

r = expect_ok(charttool("templates", "barchart_mpl"), "templates TEMPLATE_ID")
check("Result types: scalar" in r.stdout and "Plots scalar results as a bar chart" in r.stdout, "templates TEMPLATE_ID: header and description")
check('    yaxis_log = "false"\n        Y axis: Logarithmic; true/false\n' in r.stdout, f"templates TEMPLATE_ID: a property: {r.stdout}")
check("simplify" not in r.stdout, "templates TEMPLATE_ID: push buttons are not listed")
r = expect_ok(charttool("templates", "linechart_mpl"), "templates linechart_mpl")
check('    linewidth = "1.5"\n        Lines: Line width; number 0.0..100.0\n' in r.stdout, "templates TEMPLATE_ID: a decimal spinner")
r = expect_ok(charttool("templates", "barchart_mpl", "--json"), "templates TEMPLATE_ID --json")
props = {p["key"]: p for p in json.loads(r.stdout)["properties"]}
check(props["filter"]["syntax"] == "filter" and props["cap_size"]["maximum"] == 10 and props["simplify"]["kind"] == "action", "templates TEMPLATE_ID --json: properties")
expect_error(charttool("templates", "barchrt_mpl"), "did you mean 'barchart_mpl'", "templates with a mistyped ID")

#
# add, set, copy, remove
#
from omnetpp.scave.analysis import load_anf_file
from omnetpp.scave.charttemplate import load_chart_templates
from omnetpp.scave._version import __version__

def load(file):
    return load_anf_file(os.path.join(WORK_DIR, file))

def names(folder):
    return [item.name for item in folder.items]

def expect_unchanged_on_error(file, result, expected_text, what):
    before = read(file)
    expect_error(result(), expected_text, what)
    check(read(file) == before, f"{what}: nothing is written on error")

edit = make_fixture(os.path.join(WORK_DIR, "edit.anf"))
c1, f1, c2, f2, c3, c4 = ids_of(edit)
original = read("edit.anf")
max_id = max(int(id) for id in ids_of(edit))

# add
r = expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--name", "Throughput", "-D", "filter=name =~ x", "-D", "yaxis_log=true"), "add")
new_id = r.stdout.split()[2].removeprefix("id=")
check(r.stdout == f'Added chart id={new_id} "Throughput" (barchart_mpl)\n', f"add: output: {r.stdout!r}")
check(int(new_id) > max_id, f"add: the new chart gets an unused ID: {new_id}")
a = load("edit.anf")
chart = a.root_folder.items[-1]
check(chart.id == new_id and chart.name == "Throughput" and chart.template == "barchart_mpl", "add: the chart is appended to the top level")
check(chart.properties["filter"] == "name =~ x" and chart.properties["yaxis_log"] == "true" and chart.properties["legend_placement"] == "upper right", "add: properties")
check(chart.result_types == "scalar" and chart.created_with == "OMNeT++ " + __version__, "add: the attributes the IDE writes")
check(chart.script == load_chart_templates()["barchart_mpl"].script, "add: the script of the template")

# removing the added chart restores the file byte by byte: an edit leaves the rest of the file as it was
expect_ok(charttool("remove", "edit.anf", "--id", new_id), "remove the added chart")
check(read("edit.anf") == original, "add + remove restores the original file")

r = expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--folder", f2, "--before", c3), "add --folder --before")
check(r.stdout.endswith(f' in folder id={f2} "Inner"\n'), f"add --folder: output: {r.stdout!r}")
check(names(load("edit.anf").find_item(f2)) == ["Bar Chart with Matplotlib", "Nothing"], "add --folder --before")
expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--name", "First", "--before", c2), "add --before")
check(names(load("edit.anf").find_item(f1)) == ["First", "Collisions", "Inner"], "add --before an item puts the chart into the item's folder")
r = expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--name", "F", "-F", "filter=-", "--json", input="name =~ a\n  OR name =~ b\n"), "add -F from stdin")
change = json.loads(r.stdout)["changes"][0]
check(change["action"] == "add" and change["kind"] == "chart" and change["template"] == "barchart_mpl" and change["folder_id"] is None, f"add --json: {change}")
check(change["properties"] == {"filter": "name =~ a\n  OR name =~ b\n"}, f"add --json: properties: {change}")
check(load("edit.anf").find_item(change["id"]).properties["filter"] == "name =~ a\n  OR name =~ b\n", "-F keeps the content as it is")

expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchrt"), "did you mean 'barchart_mpl'", "add with a mistyped template ID")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "-D", "titel=x"), "chart template barchart_mpl has no property 'titel'; did you mean 'title'?", "add with a mistyped property")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "-D", "yaxis_log=yes"), "use --no-check to set it anyway", "add with an invalid value")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "-D", "title"), "KEY=VALUE expected", "add -D without a value")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "-D", "title=a", "-D", "title=b"), "assigned more than once", "add with a property assigned twice")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "-F", "title=-", "-F", "filter=-", input="x"), "Standard input can only be read once", "add with stdin read twice")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "--folder", c1), "is not a folder", "add --folder of a chart")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "--folder", f1, "--before", c3), "is not in the --folder", "add --before an item in another folder")
expect_unchanged_on_error("edit.anf", lambda: charttool("add", "edit.anf", "barchart_mpl", "--before", "99999"), "no chart or folder with this ID", "add --before a missing ID")
r = expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--name", "Forced", "-D", "yaxis_log=yes", "-D", "custom=1", "--no-check", "--json"), "add --no-check")
forced = json.loads(r.stdout)["changes"][0]["id"]
check(load("edit.anf").find_item(forced).properties["custom"] == "1", "add --no-check adds an unknown property")
# --force means overwriting a file ("new"), not skipping the property checks
r = charttool("set", "edit.anf", "--id", forced, "-D", "other=x", "--force")
check(r.returncode == 2 and "unrecognized arguments: --force" in r.stderr, f"set --force: exit code {r.returncode}, stderr: {r.stderr}")

# set
r = expect_ok(charttool("set", "edit.anf", "--id", c1, "-D", "title=T", "-D", "yaxis_log=true"), "set")
check(r.stdout == f'chart id={c1} "Utilization": set title = "T" (was "")\nchart id={c1} "Utilization": set yaxis_log = "true" (was "false")\n', f"set: output: {r.stdout!r}")
check(load("edit.anf").find_item(c1).properties["yaxis_log"] == "true", "set: file")
r = expect_ok(charttool("set", "edit.anf", "--id", c1, "--reset", "yaxis_log", "--name", "Util"), "set --reset --name")
check(r.stdout == f'chart id={c1} "Utilization": reset yaxis_log = "false" (was "true")\nchart id={c1} "Utilization": renamed to "Util"\n', f"set --reset: output: {r.stdout!r}")
chart = load("edit.anf").find_item(c1)
check(chart.properties["yaxis_log"] == "false" and chart.name == "Util", "set --reset --name: file")
r = expect_ok(charttool("set", "edit.anf", "--id", forced, "-D", "custom=2"), "set a property that the dialog pages do not define, but the chart has")
r = expect_ok(charttool("set", "edit.anf", "--id", forced, "-D", "other=x", "--no-check", "--json"), "set --no-check of a new property")
check(json.loads(r.stdout)["changes"] == [{"action": "set", "id": forced, "key": "other", "value": "x", "old_value": None}], f"set --json: {r.stdout}")
expect_ok(charttool("set", "edit.anf", "--id", f2, "--name", "Renamed"), "set --name of a folder")
check(load("edit.anf").find_item(f2).name == "Renamed", "set --name of a folder: file")

expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "-D", "title=x"), '"set" needs a selection', "set without a selection")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c1), "Nothing to set", "set with nothing to set")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--all", "--id", c1, "-D", "title=x"), "--all cannot be combined", "set --all with a selector")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", f1, "-D", "title=x"), "Folders have no properties", "set a property of a folder")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", f"{c1},{c2}", "--name", "x"), "--name needs exactly one", "set --name of two items")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c1, "-D", "title=x", "--reset", "title"), "both assigned and reset", "set and reset the same property")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c1, "--reset", "titel"), "did you mean 'title'", "set --reset of a mistyped property")
# all charts are checked before any is changed: c4 (a line chart) has no "groups"
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", f"{c1},{c4}", "-D", "groups=x"), f'chart id={c4} "Radio states" has no property \'groups\'', "set a property that only one of the charts has")

# set --reset-all: all properties back to their defaults, except those assigned in the same command, and those without a default
expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--name", "ToReset", "-D", "title=T", "-D", "yaxis_log=true", "-D", "custom=1", "-D", "filter=name =~ x", "--no-check"), "add a chart to reset")
to_reset = [c for c in load("edit.anf").collect_charts() if c.name == "ToReset"][0].id
r = expect_ok(charttool("set", "edit.anf", "--id", to_reset, "--reset-all", "-D", "filter=name =~ y", "--dry-run"), "set --reset-all --dry-run")
r = expect_ok(charttool("set", "edit.anf", "--id", to_reset, "--reset-all", "-D", "filter=name =~ y"), "set --reset-all")
check(r.stdout == f'chart id={to_reset} "ToReset": set filter = "name =~ y" (was "name =~ x")\n'
                  f'chart id={to_reset} "ToReset": reset title = "" (was "T")\n'
                  f'chart id={to_reset} "ToReset": reset yaxis_log = "false" (was "true")\n'
                  f'chart id={to_reset} "ToReset": kept 1 properties that have no default (the dialog pages do not define them): custom\n', f"set --reset-all: output: {r.stdout!r}")
chart = load("edit.anf").find_item(to_reset)
check(chart.properties == dict(load_chart_templates()["barchart_mpl"].properties, filter="name =~ y", custom="1"), "set --reset-all: file")
r = expect_ok(charttool("set", "edit.anf", "--id", to_reset, "--reset-all", "-D", "filter=name =~ y", "--json"), "set --reset-all again")
check([c["action"] for c in json.loads(r.stdout)["changes"]] == ["set", "unchanged", "keep"], f"set --reset-all again: {r.stdout}")
r = expect_ok(charttool("set", "edit.anf", "--id", to_reset, "--reset-all"), "set --reset-all, also the filter")
check(load("edit.anf").find_item(to_reset).properties["filter"] == "", "set --reset-all resets the filter, too")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", to_reset, "--reset-all", "--reset", "title"), "--reset cannot be combined with --reset-all", "set --reset-all --reset")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", f1, "--reset-all"), "Folders have no properties", "set --reset-all of a folder")
expect_ok(charttool("remove", "edit.anf", "--id", to_reset), "remove the reset chart")

# set --unset removes a property that the dialog pages do not define
expect_ok(charttool("add", "edit.anf", "barchart_mpl", "--name", "ToUnset", "-D", "leftover=1", "-D", "other=2", "--no-check"), "add a chart with undefined properties")
to_unset = [c for c in load("edit.anf").collect_charts() if c.name == "ToUnset"][0].id
r = expect_ok(charttool("set", "edit.anf", "--id", to_unset, "--unset", "leftover"), "set --unset")
check(r.stdout == f'chart id={to_unset} "ToUnset": removed property leftover (was "1")\n', f"set --unset: output: {r.stdout!r}")
props = load("edit.anf").find_item(to_unset).properties
check("leftover" not in props and props["other"] == "2", "set --unset: file")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", to_unset, "--unset", "leftover"), "has no property 'leftover'", "set --unset of a missing property")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", to_unset, "--unset", "title"), "is defined by the dialog pages", "set --unset of a property that the dialog pages define")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", to_unset, "--unset", "other", "-D", "other=3"), "is both assigned and removed", "set --unset and -D of the same property")
r = expect_ok(charttool("set", "edit.anf", "--id", to_unset, "--unset", "title", "--unset", "other", "--no-check", "--json"), "set --unset --no-check")
check([(c["action"], c["key"]) for c in json.loads(r.stdout)["changes"]] == [("unset", "title"), ("unset", "other")] and "title" not in load("edit.anf").find_item(to_unset).properties, f"set --unset --no-check: {r.stdout}")
# set --update-from-template names the properties that the template's dialog pages do not define
expect_ok(charttool("set", "edit.anf", "--id", to_unset, "-D", "leftover=1", "--no-check"), "add an undefined property")
r = expect_ok(charttool("set", "edit.anf", "--id", to_unset, "--update-from-template"), "set --update-from-template of a chart with an undefined property")
check(r.stdout.endswith(f'chart id={to_unset} "ToUnset": 1 properties are not defined by the dialog pages of template barchart_mpl, and are kept: leftover ("set --unset" removes them)\n'), f"set --update-from-template of a chart with an undefined property: {r.stdout!r}")
check(load("edit.anf").find_item(to_unset).properties["title"] == "", "set --update-from-template adds the missing property back")
expect_ok(charttool("remove", "edit.anf", "--id", to_unset), "remove the chart")

# set --script
r = expect_ok(charttool("set", "edit.anf", "--id", c1, "--script", "-", input="print('hello')\n"), "set --script -")
check(r.stdout == f'chart id={c1} "Util": replaced the chart script\n', f"set --script: output: {r.stdout!r}")
check(load("edit.anf").find_item(c1).script == "print('hello')\n", "set --script: file")
r = expect_ok(charttool("show", "edit.anf", "--id", c1, "--script"), "show --script after set --script")
check(r.stdout == "print('hello')\n", f"show --script prints the script as it is: {r.stdout!r}")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", f"{c1},{c2}", "--script", "-", input="x"), "--script needs exactly one chart", "set --script of two charts")

# set --update-from-template, on charts made to look like ones created with an older version of their templates:
# another script, other dialog pages, and fewer properties
from omnetpp.scave.analysis import Analysis, Folder, DialogPage
templates = load_chart_templates()
def old_chart(name, template_id):
    # the templates of older versions had no "Unit:" fields for the axes
    chart = templates[template_id].create_chart(name=name, props={"filter": "name =~ x", "title": "Mine"})
    chart.script = "print('old')\n"
    chart.dialog_pages = [DialogPage(p.id, p.label, re.sub(r'\s*<label text="Unit:"/>\s*<text x:id="[xy]axis_unit".*?</text>', "", p.content, flags=re.DOTALL))
                          for p in chart.dialog_pages]
    for key in ["xaxis_unit", "yaxis_unit"]:
        chart.properties.pop(key, None)
    return chart
old1, old2 = old_chart("Old bar chart", "barchart_mpl"), old_chart("Old line chart", "linechart_mpl")
no_template = templates["barchart_mpl"].create_chart(name="No template")
no_template.template = None
Analysis(items=[old1, old2, Folder(name="F", items=[no_template])]).to_anf_file(os.path.join(WORK_DIR, "old.anf"))
# show and check tell whether a chart differs from its template
r = expect_ok(charttool("show", "old.anf", "--id", f"{old1.id},{no_template.id}"), "show of a chart that differs from its template")
check("    template: barchart_mpl (script differs, dialog pages differ)\n" in r.stdout and "    template: -\n" in r.stdout, f"show: the template line of a differing chart and of one without a template: {r.stdout}")
shown = json.loads(expect_ok(charttool("show", "old.anf", "--id", f"{old1.id},{no_template.id}", "--json"), "show --json of a differing chart").stdout)
check([(c["script_matches_template"], c["pages_match_template"]) for c in shown] == [(False, False), (None, None)], f"show --json: the template comparison: {shown}")
r = charttool("check", "old.anf")
check(f'2 chart(s) differ from their chart templates in script or dialog pages (edited, or the template has changed; see "show" and "set --update-from-template"): '
      f'chart id={old1.id} "Old bar chart", chart id={old2.id} "Old line chart"\n' in r.stdout, f"check: the charts that differ from their templates: {r.stdout}")
checked = json.loads(charttool("check", "old.anf", "--json").stdout)
check([(c["script_matches_template"], c["pages_match_template"]) for c in checked["charts"]] == [(False, False), (False, False), (None, None)], f"check --json: the template comparison: {checked}")
check(all("template" not in f["message"] for c in checked["charts"] for f in c["findings"]), f"check: differing from the template is not a finding: {checked}")
# yaxis_unit is defined only by the template's current dialog pages, so it can be set together with the update
expect_unchanged_on_error("old.anf", lambda: charttool("set", "old.anf", "--id", old1.id, "-D", "yaxis_unit=s"), "has no property 'yaxis_unit'", "set a property of an old chart")
r = expect_ok(charttool("set", "old.anf", "--id", old1.id, "--update-from-template", "-D", "yaxis_unit=s"), "set --update-from-template")
check(r.stdout == f'chart id={old1.id} "Old bar chart": replaced the script and the dialog pages with those of template barchart_mpl\n'
                  f'chart id={old1.id} "Old bar chart": set yaxis_unit = "s" (new property)\n', f"set --update-from-template: output: {r.stdout!r}")
chart = load("old.anf").find_item(old1.id)
template = templates["barchart_mpl"]
check(chart.script == template.script and [(p.id, p.label, p.content) for p in chart.dialog_pages] == [(p.id, p.label, p.content) for p in template.dialog_pages], "set --update-from-template: script and dialog pages")
check(chart.properties["filter"] == "name =~ x" and chart.properties["title"] == "Mine" and chart.properties["yaxis_unit"] == "s", "set --update-from-template: properties")
r = expect_ok(charttool("show", "old.anf", "--id", old1.id), "show of an updated chart")
check("    template: barchart_mpl (script matches, dialog pages match)\n" in r.stdout, f"show: the template line of an updated chart: {r.stdout}")
check(f'1 chart(s) differ from their chart templates' in charttool("check", "old.anf").stdout, "check: one differing chart left")
r = expect_ok(charttool("set", "old.anf", "--id", f"{old1.id},{old2.id}", "--update-from-template", "--json"), "set --update-from-template of two charts")
changes = json.loads(r.stdout)["changes"]
check([(c["action"], c["id"], c.get("key")) for c in changes] == [("update_from_template", old1.id, None), ("update_from_template", old2.id, None),
                                                                  ("add_property", old2.id, "xaxis_unit"), ("add_property", old2.id, "yaxis_unit")], f"set --update-from-template of two charts: {changes}")
check(changes[0]["script_changed"] is False and changes[0]["pages_changed"] is False and changes[1]["script_changed"] is True and changes[1]["pages_changed"] is True, f"set --update-from-template --json: {changes[:2]}")
expect_unchanged_on_error("old.anf", lambda: charttool("set", "old.anf", "--id", no_template.id, "--update-from-template"), "No template to update from", "set --update-from-template of a chart without template")
expect_unchanged_on_error("old.anf", lambda: charttool("set", "old.anf", "--id", old1.id, "--update-from-template", "--script", "-", input="x"), "cannot be combined with --script", "set --update-from-template --script")
expect_unchanged_on_error("old.anf", lambda: charttool("set", "old.anf", "--id", f"{old1.id},{no_template.id}", "--update-from-template"), "No template to update from", "set --update-from-template: all charts are checked first")

# set --page: a new control on the PLOT page; its property is added with its default, and can be set in the same command
plot_page = expect_ok(charttool("show", "edit.anf", "--id", c1, "--page", "PLOT"), "show --page").stdout
insert_at = plot_page.rindex("  </x:children>")
new_plot_page = plot_page[:insert_at] + '    <label text="My label:"/>\n    <text x:id="my_label" x:id.default="hello" x:style="BORDER"/>\n' + plot_page[insert_at:]
r = expect_ok(charttool("set", "edit.anf", "--id", c1, "--page", "PLOT=-", input=new_plot_page), "set --page")
check(r.stdout == f'chart id={c1} "Util": replaced dialog page PLOT "Plot"\nchart id={c1} "Util": added property my_label = "hello" (defined by the new dialog page)\n', f"set --page: output: {r.stdout!r}")
chart = load("edit.anf").find_item(c1)
check([p for p in chart.dialog_pages if p.id == "PLOT"][0].content == new_plot_page and chart.properties["my_label"] == "hello", "set --page: file")
r = expect_ok(charttool("set", "edit.anf", "--id", c1, "--page", "plot=-", "-D", "my_label=x", "--json", input=new_plot_page), "set --page with -D")
check([c["action"] for c in json.loads(r.stdout)["changes"]] == ["set_page", "set"], f"set --page -D: {r.stdout}")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c1, "--page", "PLOT=-", input="<foo/>"), "its root element is <foo>, not <xswt>", "set --page with content that is not XSWT")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c1, "--page", "PLOT=-", input="<xswt><"), "the content is not valid XSWT", "set --page with malformed content")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c1, "--page", "PLT=-", input=new_plot_page), "has no dialog page 'PLT'", "set --page of a missing page")
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", f"{c1},{c2}", "--page", "PLOT=-", input=new_plot_page), "--page needs exactly one chart", "set --page of two charts")
# a property that only the new page defines cannot be set without it
expect_unchanged_on_error("edit.anf", lambda: charttool("set", "edit.anf", "--id", c2, "-D", "my_label=x"), "has no property 'my_label'", "set a property that the dialog pages do not define")

# copy
before_copy = load("edit.anf")
r = expect_ok(charttool("copy", "edit.anf", "--id", c4), "copy")
copy_id = r.stdout.split("to chart id=")[1].split()[0]
check(r.stdout == f'Copied chart id={c4} "Radio states" to chart id={copy_id} "Radio states"\n', f"copy: output: {r.stdout!r}")
a = load("edit.anf")
root_ids = [item.id for item in a.root_folder.items]
check(root_ids.index(copy_id) == root_ids.index(c4) + 1, "copy: the copy is right after the original")
check(a.find_item(copy_id).properties == a.find_item(c4).properties and a.find_item(copy_id).script == a.find_item(c4).script, "copy: same properties and script")
r = expect_ok(charttool("copy", "edit.anf", "--id", f1, "--folder", "root", "--json"), "copy a folder")
change = json.loads(r.stdout)["changes"][0]
a = load("edit.anf")
folder_copy = a.find_item(change["new_id"])
check(change["kind"] == "folder" and a.root_folder.items[-1] is folder_copy, f"copy --folder root: {change}")
check(len(a.collect_items(folder_copy)) == len(a.collect_items(a.find_item(f1))), "copy of a folder is deep")
check(not ({i.id for i in a.collect_items(folder_copy)} & {i.id for i in a.collect_items(a.find_item(f1))}), "copy of a folder: the contents get new IDs")
r = expect_ok(charttool("copy", "edit.anf", "--id", c3, "--name", "Copied", "--before", c2), "copy --name --before")
check("Copied" in names(load("edit.anf").find_item(f1)), "copy --before: into the folder of the --before item")
expect_unchanged_on_error("edit.anf", lambda: charttool("copy", "edit.anf", "--id", f"{c1},{c2}", "--name", "x"), "--name needs exactly one", "copy --name of two items")

# remove
expect_unchanged_on_error("edit.anf", lambda: charttool("remove", "edit.anf", "--id", f1), "is not empty; use -r", "remove a folder that is not empty")
expect_unchanged_on_error("edit.anf", lambda: charttool("remove", "edit.anf"), '"remove" needs a selection', "remove without a selection")
n = len(load("edit.anf").collect_items(load("edit.anf").find_item(f1)))
r = expect_ok(charttool("remove", "edit.anf", "--id", f"{f1},{c3}", "-r"), "remove -r")
check(r.stdout == f'Removed folder id={f1} "Outer" with its contents ({n} item(s))\n', f"remove -r: an item in a removed folder is not removed again: {r.stdout!r}")
check(load("edit.anf").find_item(f1) is None and load("edit.anf").find_item(c3) is None, "remove -r: file")
r = expect_ok(charttool("remove", "edit.anf", "--all"), "remove --all")
a = load("edit.anf")
check(a.collect_charts() == [] and [(f.id, f.name) for f in a.collect_folders()] == [(folder_copy.id, "Outer"), (folder_copy.items[2].id, "Renamed")], "remove --all removes the charts, not the folders")

#
# mkfolder, move
#
tree = make_fixture(os.path.join(WORK_DIR, "tree.anf"))
c1, f1, c2, f2, c3, c4 = ids_of(tree)

r = expect_ok(charttool("mkfolder", "tree.anf", "Empty"), "mkfolder")
empty = r.stdout.split()[2].removeprefix("id=")
check(r.stdout == f'Created folder id={empty} "Empty"\n', f"mkfolder: output: {r.stdout!r}")
a = load("tree.anf")
check(a.root_folder.items[-1].id == empty and a.root_folder.items[-1].items == [], "mkfolder appends an empty folder to the top level")
r = expect_ok(charttool("mkfolder", "tree.anf", "Sub", "--folder", f1, "--before", f2, "--json"), "mkfolder --folder --before")
change = json.loads(r.stdout)["changes"][0]
check(change == {"action": "mkfolder", "kind": "folder", "id": change["id"], "name": "Sub", "folder_id": f1}, f"mkfolder --json: {change}")
sub = change["id"]
check(names(load("tree.anf").find_item(f1)) == ["Collisions", "Sub", "Inner"], "mkfolder --before")

# into an empty folder; several items keep their document order, whatever order they were selected in
r = expect_ok(charttool("move", "tree.anf", "--id", f"{c4},{c1}", "--folder", empty), "move into an empty folder")
check(r.stdout == f'Moved chart id={c1} "Utilization" to folder id={empty} "Empty"\nMoved chart id={c4} "Radio states" to folder id={empty} "Empty"\n', f"move: output: {r.stdout!r}")
a = load("tree.anf")
check(names(a.find_item(empty)) == ["Utilization", "Radio states"] and names(a.root_folder) == ["Outer", "Empty"], "move: file")
r = expect_ok(charttool("move", "tree.anf", "--id", c4, "--before", c2), "move --before")
check(r.stdout == f'Moved chart id={c4} "Radio states" to folder id={f1} "Outer", before chart id={c2} "Collisions"\n', f"move --before: output: {r.stdout!r}")
check(names(load("tree.anf").find_item(f1)) == ["Radio states", "Collisions", "Sub", "Inner"], "move --before: into the folder of the --before item")
r = expect_ok(charttool("move", "tree.anf", "--id", f2, "--folder", "root", "--json"), "move a folder to the top level")
check(json.loads(r.stdout)["changes"] == [{"action": "move", "kind": "folder", "id": f2, "folder_id": None, "before_id": None}], f"move --json: {r.stdout}")
check(names(load("tree.anf").root_folder) == ["Outer", "Empty", "Inner"], "move a folder: file")
r = expect_ok(charttool("move", "tree.anf", "Radio", "--folder", "root"), "move with a chart name selector")
check(names(load("tree.anf").root_folder) == ["Outer", "Empty", "Inner", "Radio states"], "move with a chart name selector: file")

expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", c1), "needs a destination", "move without a destination")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--folder", "root"), '"move" needs a selection', "move without a selection")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", f1, "--folder", sub), "into itself or into one of its subfolders", "move a folder into its subfolder")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", f1, "--folder", f1), "into itself or into one of its subfolders", "move a folder into itself")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", f"{c1},{c2}", "--before", c2), "is one of the items to move", "move before a moved item")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", f"{f1},{c2}", "--folder", "root"), "which is also selected", "move a folder and an item in it")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", c1, "--folder", c2), "is not a folder", "move into a chart")
expect_unchanged_on_error("tree.anf", lambda: charttool("mkfolder", "tree.anf", "X", "--before", "99999"), "no chart or folder with this ID", "mkfolder --before a missing ID")

# --after: the mirror of --before, in all commands that place an item
r = expect_ok(charttool("move", "tree.anf", "--id", c4, "--after", f1), "move --after")
check(r.stdout == f'Moved chart id={c4} "Radio states" to the top level, after folder id={f1} "Outer"\n', f"move --after: output: {r.stdout!r}")
check(names(load("tree.anf").root_folder) == ["Outer", "Radio states", "Empty", "Inner"], "move --after: file")
expect_ok(charttool("move", "tree.anf", "--id", c4, "--after", f2), "move --after the last item")
check(names(load("tree.anf").root_folder) == ["Outer", "Empty", "Inner", "Radio states"], "move --after the last item: file")
expect_ok(charttool("move", "tree.anf", "--id", f"{c4},{c1}", "--after", c2), "move two items --after")
check(names(load("tree.anf").find_item(f1)) == ["Collisions", "Utilization", "Radio states", "Sub"], "move two items --after: into the folder of the --after item, in document order")
expect_ok(charttool("move", "tree.anf", "--id", c1, "--after", c2), "move an item --after the one it already follows")
check(names(load("tree.anf").find_item(f1)) == ["Collisions", "Utilization", "Radio states", "Sub"], "move an item --after the one it already follows: file")
expect_ok(charttool("mkfolder", "tree.anf", "After", "--after", c2), "mkfolder --after")
expect_ok(charttool("add", "tree.anf", "barchart_mpl", "--name", "Added", "--after", sub, "--folder", f1), "add --after the last item, with --folder")
expect_ok(charttool("copy", "tree.anf", "--id", c4, "--name", "Copied", "--after", empty), "copy --after")
a = load("tree.anf")
check(names(a.find_item(f1)) == ["Collisions", "After", "Utilization", "Radio states", "Sub", "Added"] and names(a.root_folder) == ["Outer", "Empty", "Copied", "Inner"], "mkfolder, add, copy --after: file")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", c1, "--before", c2, "--after", c4), "--before and --after cannot be used together", "move --before --after")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", f"{c1},{c2}", "--after", c2), "is one of the items to move", "move after a moved item")
expect_unchanged_on_error("tree.anf", lambda: charttool("move", "tree.anf", "--id", c1, "--after", c2, "--folder", "root"), "is not in the --folder", "move --after an item that is not in the --folder")
expect_unchanged_on_error("tree.anf", lambda: charttool("mkfolder", "tree.anf", "X", "--after", "99999"), "no chart or folder with this ID", "mkfolder --after a missing ID")

#
# check
#
checked = make_fixture(os.path.join(WORK_DIR, "check.anf"))
c1, f1, c2, f2, c3, c4 = ids_of(checked)

def check_json(*args):
    r = charttool("check", "check.anf", "--json", *args)
    return r.returncode, json.loads(r.stdout)

def chart_findings(result, id):
    return [(f["level"], f["message"]) for chart in result["charts"] if chart["id"] == id for f in chart["findings"]]

# the fixture: only "Nothing" has a problem, and a warning does not change the exit code
r = expect_ok(charttool("check", "check.anf"), "check")
check(r.stdout.startswith('input "../../../../samples/resultfiles/aloha/PureAlohaExperiment-*.sca": 42 result file(s)\n'), f"check: inputs: {r.stdout}")
check(f'chart id={c1} "Utilization": the filter matches 42 scalars\n' in r.stdout, f"check: the matches of a chart: {r.stdout}")
check(f'chart id={c3} "Nothing": warning: the filter matches no results\n' in r.stdout, f"check: a chart whose filter matches nothing: {r.stdout}")
check(r.stdout.endswith("2 input(s), 4 chart(s) checked: 0 error(s), 1 warning(s), 0 note(s)\n"), f"check: summary: {r.stdout}")
expect_error(charttool("check", "check.anf", "--strict"), "", "check --strict exits with 1 on a warning")
check(charttool("check", "check.anf", "--id", c1, "--strict").returncode == 0, "check --strict without warnings")
code, result = check_json("--id", f2)
check(code == 0 and [c["id"] for c in result["charts"]] == [c3], f"check --id FOLDER checks the charts in it: {result['charts']}")
check(result["inputs"][0] == {"pattern": "../../../../samples/resultfiles/aloha/PureAlohaExperiment-*.sca", "files": 42, "findings": []}, f"check --json: input: {result['inputs'][0]}")
check(result["charts"][0]["counts"] == {"parameter": 0, "scalar": 0, "vector": 0, "statistics": 0, "histogram": 0}, f"check --json: counts: {result['charts'][0]}")
check((result["errors"], result["warnings"], result["notes"]) == (0, 1, 0), f"check --json: totals: {result}")

# filters
expect_ok(charttool("set", "check.anf", "--id", c2, "-D", "filter=aa bb"), "set a filter with a syntax error")
code, result = check_json("--id", c2)
check(code == 1 and chart_findings(result, c2) == [("error", "invalid filter: Parse error in match expression: syntax error")], f"check: a syntax error in a filter is an error: {result}")
expect_ok(charttool("set", "check.anf", "--id", c4, "-D", "filter=name =~ channelUtilization:last"), "set a scalar filter on a line chart")
code, result = check_json("--id", c4)
check(chart_findings(result, c4) == [("warning", "the filter matches no vectors, which this chart plots, only 42 scalars")], f"check: a filter that matches only results that the chart does not plot: {result}")
expect_ok(charttool("set", "check.anf", "--id", c1, "-D", "filter=name =~ channelUtilization:last OR name =~ radioState:vector"), "set a filter that matches two types")
r = expect_ok(charttool("check", "check.anf", "--id", c1), "check a filter that matches two types")
check(f'chart id={c1} "Utilization": the filter matches 42 scalars\nchart id={c1} "Utilization": note: the filter also matches 20 vectors, which this chart does not plot\n' in r.stdout, f"check: matches of another type are a note: {r.stdout}")
# fields of statistics are plotted as scalars with include_fields=true
expect_ok(charttool("set", "check.anf", "--id", c1, "-D", "filter=name =~ collisionLength:histogram OR name =~ collisionLength:histogram:mean"), "set a filter for a histogram and its field")
check(chart_findings(check_json("--id", c1)[1], c1) == [("warning", "the filter matches no scalars, which this chart plots, only 42 histograms")], "check: histograms on a bar chart")
expect_ok(charttool("set", "check.anf", "--id", c1, "-D", "include_fields=true"), "set include_fields")
code, result = check_json("--id", c1)
check(chart_findings(result, c1) == [] and result["charts"][0]["counts"]["scalar"] == 42, f"check: the fields of statistics count as scalars with include_fields: {result}")

# properties and templates
expect_ok(charttool("set", "check.anf", "--id", c1, "-D", "legend_placement=right", "-D", "custom=1", "--no-check"), "set properties with --no-check")
findings = chart_findings(check_json("--id", c1)[1], c1)
check(("note", "property 'custom' is not defined by the chart's dialog pages, it cannot be edited in the IDE") in findings, f"check: an unknown property is a note: {findings}")
check(len(findings) == 2 and findings[0][0] == "warning" and "'legend_placement' must be one of" in findings[0][1], f"check: an invalid property value is a warning: {findings}")
with open(os.path.join(WORK_DIR, "check.anf"), encoding="utf-8") as f:
    content = f.read()
with open(os.path.join(WORK_DIR, "check.anf"), "w", encoding="utf-8") as f:
    f.write(content.replace('template="linechart_mpl"', 'template="no_such_template"'))
check(chart_findings(check_json("--id", c4)[1], c4)[0] == ("warning", "its chart template 'no_such_template' is not available (see -I); \"set --update-from-template\" cannot be used"), "check: a missing template")

# inputs
expect_ok(charttool("add", "check.anf", "--input", "nope/*.sca", "--input", "/nosuchproject/x.sca"), "add inputs that match nothing")
code, result = check_json("--id", c3)
check(code == 1 and result["inputs"][2] == {"pattern": "nope/*.sca", "files": 0, "findings": [{"level": "warning", "message": "matches no result files"}]}, f"check: an input that matches no files: {result['inputs'][2]}")
check(result["inputs"][3]["files"] is None and result["inputs"][3]["findings"][0]["message"].startswith("cannot resolve the workspace path, use -p or -w"), f"check: a workspace path of an unknown project: {result['inputs'][3]}")
expect_ok(charttool("new", "noinputs.anf"), "new without inputs")
r = expect_ok(charttool("check", "noinputs.anf"), "check without inputs")
check(r.stdout == "noinputs.anf: warning: the analysis has no inputs\n0 input(s), 0 chart(s) checked: 0 error(s), 1 warning(s), 0 note(s)\n", f"check: no inputs: {r.stdout!r}")

#
# closed standard output, as with "| head": a quiet exit with the code of SIGPIPE
#
def charttool_closed_stdout(*args):
    """
    Runs opp_charttool with its standard output connected to a pipe that is closed
    before it writes anything, and returns (exit code, stderr).
    """
    p = subprocess.Popen(["opp_charttool", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         cwd=WORK_DIR, env=dict(os.environ, MPLBACKEND="Agg"))
    p.stdout.close()
    stderr = p.stderr.read()
    p.wait()
    return p.returncode, stderr

# a short output is written when the tool exits; a long one, while the command runs
for args, what in [(["templates"], "a short output"), (["templates", "--json", "--properties"], "a long output")]:
    code, stderr = charttool_closed_stdout(*args)
    check(code == 141 and stderr == "", f"closed stdout, {what}: exit code {code}, stderr: {stderr!r}")
from omnetpp.scave.analysis import Analysis
printing_chart = load_chart_templates()["barchart_mpl"].create_chart(name="Printing")
printing_chart.script = "print('x' * 100000)\n"
Analysis(items=[printing_chart]).to_anf_file(os.path.join(WORK_DIR, "printing.anf"))
code, stderr = charttool_closed_stdout("run", "printing.anf", "--no-show")
check(code == 141 and stderr == "", f"closed stdout, a chart script that prints: exit code {code}, stderr: {stderr!r}")

# run: -D and -F take one value each, so the chart selectors may follow them
def echo_chart(name):
    chart = load_chart_templates()["barchart_mpl"].create_chart(name=name)
    chart.script = "from omnetpp.scave import chart\nprint(chart.get_name() + ': ' + repr(chart.get_property('title')) + ' ' + repr(chart.get_property('extra')))\n"
    return chart
Analysis(items=[echo_chart("First"), echo_chart("Second")]).to_anf_file(os.path.join(WORK_DIR, "echo.anf"))
r = expect_ok(charttool("run", "echo.anf", "--no-show", "-D", "title=a b", "-D", "extra=1", "1"), "run -D with a chart selector after it")
check("Second: 'a b' '1'" in r.stdout and "First" not in r.stdout, f"run -D with a chart selector after it: {r.stdout!r}")
r = expect_ok(charttool("run", "echo.anf", "--no-show", "-D", "extra=1", "-F", "title=-", "0", input="two\nlines"), "run -F")
check("First: 'two\\nlines' '1'" in r.stdout and "Second" not in r.stdout, f"run -F: {r.stdout!r}")
expect_error(charttool("run", "echo.anf", "--no-show", "-D", "extra=1", "-D", "extra=2"), "assigned more than once", "run with a property assigned twice")
check("extra" not in load("echo.anf").collect_charts()[0].properties, "run -D does not change the analysis file")
# -p can be repeated, too
r = charttool("check", "echo.anf", "-p", "a=.", "-p", "b=.", "0")
check("1 chart(s) checked" in r.stdout and '"First"' in r.stdout, f"check with two -p options and a chart selector: {r.stdout!r} {r.stderr!r}")

def script_chart(name, script):
    chart = load_chart_templates()["barchart_mpl"].create_chart(name=name)
    chart.script = script
    return chart

# --json of run, imageexport, dataexport: the status of each chart, and the files exported; the scripts' output goes to stderr
plot_script = "import matplotlib.pyplot as plt\nfrom omnetpp.scave import chart, utils\nprint('script output')\nplt.plot([1, 2])\nutils.export_image_if_needed(chart.get_properties())\n"
json_charts = [script_chart("Plots", plot_script), script_chart("Fails", "raise RuntimeError('deliberate')\n"), script_chart("Exports nothing", "pass\n")]
Analysis(items=json_charts).to_anf_file(os.path.join(WORK_DIR, "json.anf"))
r = charttool("imageexport", "json.anf", "--json", "-f", "png", "-d", "json_out")
result = json.loads(r.stdout)
check(r.returncode == 1 and "script output" in r.stderr and 'Exporting "Plots"' in r.stderr, f"imageexport --json: exit code {r.returncode}, stderr: {r.stderr!r}")
check(result == {"file": "json.anf", "charts": [
    {"id": json_charts[0].id, "name": "Plots", "status": "ok", "exported": [os.path.join("json_out", "Plots.png")]},
    {"id": json_charts[1].id, "name": "Fails", "status": "error", "error": "RuntimeError: deliberate"},
    {"id": json_charts[2].id, "name": "Exports nothing", "status": "ok", "exported": []}]}, f"imageexport --json: {result}")
check(os.path.isfile(os.path.join(WORK_DIR, "json_out", "Plots.png")), "imageexport --json: the file exists")
r = expect_ok(charttool("run", "json.anf", "--json", "--no-show", "0", "2"), "run --json")
check(json.loads(r.stdout)["charts"] == [{"id": json_charts[0].id, "name": "Plots", "status": "ok"}, {"id": json_charts[2].id, "name": "Exports nothing", "status": "ok"}], f"run --json: {r.stdout}")
r = expect_ok(charttool("dataexport", "json.anf", "--json", "2", "-d", "json_out"), "dataexport --json")
check(json.loads(r.stdout)["charts"][0]["exported"] == [], f"dataexport --json of a chart that exports nothing: {r.stdout}")
# a file that is already where the chart would export to is not reported if this run did not write it
with open(os.path.join(WORK_DIR, "json_out", "Exports nothing.png"), "wb") as f:
    f.write(b"left here by an earlier run")
r = expect_ok(charttool("imageexport", "json.anf", "--json", "2", "-f", "png", "-d", "json_out"), "imageexport --json over a file left there earlier")
check(json.loads(r.stdout)["charts"][0]["exported"] == [], f"imageexport --json of a chart that exports nothing, over a file left there just before: {r.stdout}")
# without --json, the output is as before
r = expect_ok(charttool("imageexport", "json.anf", "0", "-f", "png", "-d", "json_out"), "imageexport")
check(r.stdout == 'Exporting "Plots"...\nscript output\n', f"imageexport without --json: {r.stdout!r}")

# -o -: the result goes to the standard output, the report to the standard error
with open(os.path.join(WORK_DIR, "echo.anf"), "rb") as f:
    echo_before = f.read()
expect_ok(charttool("set", "echo.anf", "0", "-D", "title=T", "-o", "expected.anf"), "set -o FILE")
r = expect_ok(charttool("set", "echo.anf", "0", "-D", "title=T", "-o", "-"), "set -o -")
with open(os.path.join(WORK_DIR, "expected.anf"), encoding="utf-8") as f:
    check(r.stdout == f.read(), "set -o -: the analysis file is written to the standard output")
check(r.stderr.endswith('"First": set title = "T" (was "")\n'), f"set -o -: the report is on the standard error: {r.stderr!r}")
r = expect_ok(charttool("set", "echo.anf", "0", "-D", "title=T", "-o", "-", "--json"), "set -o - --json")
check(json.loads(r.stderr)["changes"][0]["key"] == "title", f"set -o - --json: the report is on the standard error: {r.stderr!r}")
with open(os.path.join(WORK_DIR, "echo.anf"), "rb") as f:
    check(f.read() == echo_before and not os.path.exists(os.path.join(WORK_DIR, "-")), "set -o -: the analysis file is unchanged, and no file named '-' is created")

# --dry-run: the same checks and the same report, but nothing is written
r = expect_ok(charttool("set", "echo.anf", "0", "-D", "title=T", "--dry-run"), "set --dry-run")
check(r.stdout == 'chart id=66 "First": set title = "T" (was "")\nDry run: "echo.anf" was not written\n'.replace("id=66", f"id={load('echo.anf').collect_charts()[0].id}"), f"set --dry-run: output: {r.stdout!r}")
r = expect_ok(charttool("remove", "echo.anf", "--all", "--dry-run", "--json", "-o", "dry.anf"), "remove --dry-run --json -o")
result = json.loads(r.stdout)
check(result["dry_run"] is True and result["file"] == "dry.anf" and len(result["changes"]) == 2, f"remove --dry-run --json: {result}")
check(not os.path.exists(os.path.join(WORK_DIR, "dry.anf")), "--dry-run does not write the -o file")
expect_unchanged_on_error("echo.anf", lambda: charttool("set", "echo.anf", "0", "-D", "titel=T", "--dry-run"), "did you mean 'title'", "set --dry-run reports errors")
with open(os.path.join(WORK_DIR, "echo.anf"), "rb") as f:
    check(f.read() == echo_before, "--dry-run does not change the analysis file")

# -I can be repeated; a list of directories in one -I is also accepted
for id in ["tpl_a", "tpl_b"]:
    os.makedirs(os.path.join(WORK_DIR, id))
    with open(os.path.join(WORK_DIR, id, id + ".properties"), "w") as f:
        f.write(f"id = {id}\nname = Template {id}\ntype = MATPLOTLIB\nscriptFile = {id}.py\n")
    with open(os.path.join(WORK_DIR, id, id + ".py"), "w") as f:
        f.write("print('hello')\n")
def template_ids(*args):
    return {t["id"] for t in json.loads(expect_ok(charttool("templates", "--json", *args), f"templates {args}").stdout)}
check({"tpl_a", "tpl_b"} & template_ids() == set(), "templates without -I")
check({"tpl_a", "tpl_b"} & template_ids("-I", "tpl_a") == {"tpl_a"}, "templates -I")
check({"tpl_a", "tpl_b"} <= template_ids("-I", "tpl_a", "-I", "tpl_b"), "templates with two -I options")
check({"tpl_a", "tpl_b"} <= template_ids("-I", "tpl_a" + os.pathsep + "tpl_b"), "templates with a list of directories in one -I")
# show takes -I too, to compare a chart with a template of the user
Analysis(items=[load_chart_templates([os.path.join(WORK_DIR, "tpl_a")])["tpl_a"].create_chart(name="Mine")]).to_anf_file(os.path.join(WORK_DIR, "tpl.anf"))
check("    template: tpl_a (not available, see -I)\n" in expect_ok(charttool("show", "tpl.anf", "0"), "show without -I").stdout, "show: a template that is not available")
check("    template: tpl_a (script matches, dialog pages match)\n" in expect_ok(charttool("show", "tpl.anf", "0", "-I", "tpl_a"), "show -I").stdout, "show -I")
with open(os.path.join(WORK_DIR, "tpl_a", "tpl_a.py"), "w") as f:
    f.write("print('changed')\n")
check("    template: tpl_a (script differs, dialog pages match)\n" in expect_ok(charttool("show", "tpl.anf", "0", "-I", "tpl_a"), "show -I").stdout, "show -I: the template has changed")
check("differ from their chart templates" not in charttool("check", "tpl.anf").stdout and "1 chart(s) differ from their chart templates" in charttool("check", "tpl.anf", "-I", "tpl_a").stdout, "check: the summary of differing charts needs the template")

# running charts outside an IDE project (no .project file above the analysis file)
import tempfile
outside = os.path.realpath(tempfile.mkdtemp(prefix="charttool-test-"))
check(not any(os.path.exists(os.path.join(d, ".project")) or os.path.exists(os.path.join(d, ".metadata")) for d in [outside, os.path.dirname(outside)]), "the temporary directory must be outside of projects and workspaces")
os.makedirs(os.path.join(outside, "ws", "proj", "python"))
os.makedirs(os.path.join(outside, "ws", "proj", "sub"))
with open(os.path.join(outside, "ws", "proj", "python", "charttool_test_helper.py"), "w") as f:
    f.write("VALUE = 'from the project'\n")
plain_anf, proj_anf = os.path.join(outside, "plain.anf"), os.path.join(outside, "ws", "proj", "sub", "proj.anf")
Analysis(items=[script_chart("Plain", "print('plain chart ran')\n")]).to_anf_file(plain_anf)
Analysis(items=[script_chart("Importing", "import charttool_test_helper\nprint(charttool_test_helper.VALUE)\n")]).to_anf_file(proj_anf)
r = expect_ok(charttool("run", plain_anf, "--no-show"), "run outside a project")
check("plain chart ran" in r.stdout, f"run outside a project: {r.stdout!r}")
# without a project, the module in the project's python directory is not found, and the error says why
r = expect_error(charttool("run", proj_anf, "--no-show"), "No module named 'charttool_test_helper' (note: the analysis file is not in an IDE project", "run a chart that imports a project module, without a project")
# the project of the analysis file can be given with -p (also as /proj), or follows from the workspace directory (-w)
for args in [["-p", "proj=" + os.path.join(outside, "ws", "proj")], ["-p", "/proj=" + os.path.join(outside, "ws", "proj")], ["-w", os.path.join(outside, "ws")]]:
    r = expect_ok(charttool("run", proj_anf, "--no-show", *args), f"run in a project given with {args[0]}")
    check("from the project" in r.stdout, f"run in a project given with {args}: {r.stdout!r}")
# a workspace is also found by its .metadata directory, and a project by its .project file
os.makedirs(os.path.join(outside, "ws", ".metadata"))
r = expect_ok(charttool("run", proj_anf, "--no-show"), "run in a workspace found by its .metadata directory")
check("from the project" in r.stdout, f"run in a workspace found by its .metadata directory: {r.stdout!r}")
os.rmdir(os.path.join(outside, "ws", ".metadata"))
with open(os.path.join(outside, "ws", "proj", ".project"), "w") as f:
    f.write("<projectDescription><name>othername</name></projectDescription>\n")
r = expect_ok(charttool("run", proj_anf, "--no-show"), "run in a project found by its .project file")
check("from the project" in r.stdout, f"run in a project found by its .project file: {r.stdout!r}")
shutil.rmtree(outside)

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
