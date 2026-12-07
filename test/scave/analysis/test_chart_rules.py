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

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

templates = load_chart_templates()
template = templates["linechart_mpl"]

chart = template.create_chart(name="New", props={"title": "T", "yaxis_log": "true"})
chart.properties["leftover"] = "1"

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
