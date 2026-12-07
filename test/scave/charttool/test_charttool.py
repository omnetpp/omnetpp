"""
Tests for the opp_charttool command line tool. Runs opp_charttool (from the
PATH) in the "work" directory, and checks its output and the files it writes.
"""

import os
import sys
import json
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

def script_chart(name, script):
    chart = load_chart_templates()["barchart_mpl"].create_chart(name=name)
    chart.script = script
    return chart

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
