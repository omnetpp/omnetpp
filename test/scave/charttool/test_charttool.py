"""
Tests for the opp_charttool command line tool. Runs opp_charttool (from the
PATH) in the "work" directory, and checks its output and the files it writes.
"""

import os
import sys
import json
import shutil
import subprocess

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

#
# chart selection
#
aloha_anf = os.path.join(RESULTFILES_DIR, "PureAlohaExperiment.anf")
expect_error(charttool("info", aloha_anf, "0", "nonexistent"), 'String "nonexistent" does not occur', "a name substring that matches nothing, after one that matches")

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
