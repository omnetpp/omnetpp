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

# the general options (-g, -v, -l) are accepted before the command, too; also with the default command
plain = expect_ok(charttool("info", "fixture.anf"), "info").stdout
for args in [["-v", "info", "fixture.anf"], ["-g", "-l", "DEBUG", "info", "fixture.anf"], ["--log-level=INFO", "-v", "fixture.anf"], ["info", "fixture.anf", "-v", "-l", "ERROR"]]:
    check(expect_ok(charttool(*args), f"general options: {args}").stdout == plain, f"general options: {args}")
r = expect_ok(charttool("-v", "templates"), "-v templates")
check(r.stdout.startswith("Loading from: ") and r.stdout == expect_ok(charttool("templates", "-v"), "templates -v").stdout, "-v before the command is the same as after it")
r = charttool("-x", "info", "fixture.anf")
check(r.returncode == 2 and "-x" in r.stderr, f"an unknown option before the command: exit code {r.returncode}, stderr: {r.stderr}")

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
