"""
Tests for loading and saving .anf files with omnetpp.scave.analysis.
"""

import os
import sys
from omnetpp.scave.analysis import *

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

def expect_load_error(anf_file, expected_text):
    try:
        load_anf_file(anf_file)
        check(False, f"loading {anf_file} should fail")
    except RuntimeError as e:
        msg = str(e.__cause__ or e)
        check(expected_text in msg, f"loading {anf_file}: expected '{expected_text}' in the error message, got: {msg}")

# a file from before OMNeT++ 6.0 gets a specific message
expect_load_error("../anf_conversion/old_charts.anf", "created with an older version of OMNeT++")

# Saving a loaded file must reproduce the IDE's output byte by byte.
# ide_format.anf was written by the JDK serializer with the IDE's settings
# (IdeFormatFixture.java); the others were saved by the IDE.
ide_written_files = [
    "ide_format.anf",
    "../multi_project/main/test.anf",
    "../../../samples/resultfiles/Fifo.anf",
    "../../../samples/resultfiles/Net10Experiment.anf",
    "../../../samples/resultfiles/Net5SaturatedQueue.anf",
    "../../../samples/resultfiles/PureAlohaExperiment.anf",
]
os.makedirs("work", exist_ok=True)
for anf_file in ide_written_files:
    saved_file = os.path.join("work", os.path.basename(anf_file))
    load_anf_file(anf_file).to_anf_file(saved_file)
    with open(anf_file, "rb") as f1, open(saved_file, "rb") as f2:
        check(f1.read() == f2.read(), f"loading and saving {anf_file} changes it: diff {anf_file} {saved_file}")

# the loaded content is exactly what is in the file
analysis = load_anf_file("ide_format.anf")
charts = analysis.collect_charts()
check(analysis.inputs == ["results/*.sca", '/project/results/a&b <x> "y".vec'], "inputs")
check(charts[0].name == "quotes \" ' <angle> & amp, tab\tnewline\nCR\r, \u00e9\u0151 \U0001d11e", "chart name with special characters")
check(charts[0].script == "import math\n# a ]]> in a comment, and a non-BMP character: \U0001d11e\nprint('\u00e9')\n\n", "script with ']]>' and trailing newlines")
check(charts[0].dialog_pages[1].content == "", "empty dialog page")
check(charts[0].properties["filter"] == 'name =~ "x y" AND (\n    module =~ **.host[0]\n)', "multi-line property value")
check(charts[0].result_types == "scalar" and charts[0].created_with == "OMNeT++ 6.5.0", "resultTypes and createdWith")
check(charts[1].script == "" and charts[1].created_with == "", "empty script and empty createdWith")
check([c.id for c in charts] == ["1", "3", "5"], "chart IDs")

# files written by the old Python writer had whitespace around the CDATA sections
with open("work/old_python_writer.anf", "w") as f:
    f.write("""<?xml version="1.0" ?>
<analysis version="2">
    <inputs/>
    <charts id="0" name="">
        <chart id="1" type="MATPLOTLIB" name="c" template="t">
            <script>
<![CDATA[print(1)
]]>
            </script>
        </chart>
    </charts>
</analysis>
""")
check(load_anf_file("work/old_python_writer.anf").collect_charts()[0].script == "print(1)\n", "script from a file of the old Python writer")

# items with a missing or duplicate ID get a new, unique ID
with open("work/ids.anf", "w") as f:
    f.write("""<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<analysis version="2">
    <inputs/>
    <charts>
        <chart name="no id" type="MATPLOTLIB"/>
        <chart id="0" name="id 0" type="MATPLOTLIB"/>
        <folder id="7" name="id 7">
            <chart id="7" name="id 7 again" type="MATPLOTLIB"/>
        </folder>
    </charts>
</analysis>
""")
analysis = load_anf_file("work/ids.anf")
items =analysis.collect_charts() + [f for f in analysis.root_folder.items if isinstance(f, Folder)]
ids = [item.id for item in items]
check(len(set(ids)) == len(ids), f"item IDs must be unique, got: {ids}")
check(analysis.collect_charts()[1].id == "0", "an item keeps its ID if it is unique")

# characters that XML cannot store are rejected on saving, as by the IDE
try:
    Analysis(inputs=["a\x01b"], items=[]).to_anf_string()
    check(False, "saving a control character should fail")
except ValueError:
    pass

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
