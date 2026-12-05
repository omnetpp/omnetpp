"""
Tests for the Analysis, Folder and Chart classes of omnetpp.scave.analysis.
"""

import sys
from omnetpp.scave.analysis import *

failures = []

def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAILED: " + message)

# objects created without contents do not share them
folder1, folder2 = Folder(name="a"), Folder(name="b")
folder1.items.append(Chart(name="c"))
check(folder2.items == [], "two folders created without items share their item list")
analysis1, analysis2 = Analysis(), Analysis()
analysis1.inputs.append("x.sca")
analysis1.root_folder.items.append(Chart(name="c"))
check(analysis2.inputs == [] and analysis2.root_folder.items == [], "two analyses created without contents share them")

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
