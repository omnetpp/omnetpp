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

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
