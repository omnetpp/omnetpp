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

def expect_error(exception_type, func, message):
    try:
        func()
        check(False, message + ": no error")
    except exception_type:
        pass

def names(folder):
    return [item.name for item in folder.items]

# a small tree: c1, F1 [c2, F2 [c3]], c4
c1, c2, c3, c4 = Chart(name="c1"), Chart(name="c2"), Chart(name="c3"), Chart(name="c4")
f2 = Folder(name="F2", items=[c3])
f1 = Folder(name="F1", items=[c2, f2])
a = Analysis(inputs=["x.sca"], items=[c1, f1, c4])
root = a.root_folder

check([i.name for i in a.collect_items()] == ["c1", "F1", "c2", "F2", "c3", "c4"], "collect_items() order")
check(a.collect_folders() == [f1, f2], "collect_folders()")
check(a.find_item(c3.id) is c3 and a.find_item(int(f2.id)) is f2, "find_item() by string and int ID")
check(a.find_item("no such id") is None, "find_item() of a missing ID")
check(a.get_parent(c1) is root and a.get_parent(c3) is f2, "get_parent()")
expect_error(ValueError, lambda: a.get_parent(Chart()), "get_parent() of an item that is not in the Analysis")

# insert
c5 = Chart(name="c5")
a.insert_item(c5, before=c2)
check(names(f1) == ["c5", "c2", "F2"], "insert_item() before an item goes into its folder")
c6 = Chart(name="c6")
a.insert_item(c6)
check(names(root) == ["c1", "F1", "c4", "c6"], "insert_item() appends to the root folder by default")
expect_error(ValueError, lambda: a.insert_item(c6), "inserting an item twice")
expect_error(ValueError, lambda: a.insert_item(Chart(id=c1.id)), "inserting an item with an ID already used")
expect_error(ValueError, lambda: a.insert_item(Chart(), folder=f2, before=c1), "inserting before an item that is not in the folder")
expect_error(ValueError, lambda: a.insert_item(Chart(), folder=Folder()), "inserting into a folder that is not in the Analysis")

# remove
a.remove_item(c6)
check(names(root) == ["c1", "F1", "c4"], "remove_item()")
expect_error(ValueError, lambda: a.remove_item(c6), "removing an item that is not in the Analysis")

# move
a.move_item(c4, before=c1)
check(names(root) == ["c4", "c1", "F1"], "move_item() before an item in the same folder")
a.move_item(c1, folder=f2)
check(names(root) == ["c4", "F1"] and names(f2) == ["c3", "c1"], "move_item() into a folder")
a.move_item(f2, folder=root, before=c4)
check(names(root) == ["F2", "c4", "F1"], "move_item() of a folder")
expect_error(ValueError, lambda: a.move_item(f1, folder=f1), "moving a folder into itself")
a.move_item(f2, folder=f1)
expect_error(ValueError, lambda: a.move_item(f1, folder=f2), "moving a folder into its subfolder")
expect_error(ValueError, lambda: a.move_item(c4, before=c4), "moving an item before itself")
expect_error(ValueError, lambda: a.move_item(c4, folder=f2, before=c2), "moving before an item that is not in the folder")
check(a.get_parent(c4) is root, "a failed move leaves the item where it was")

# copy
c3.properties["title"] = "T"
c3.dialog_pages.append(DialogPage("P", "Page", "<xswt/>"))
copy = c3.copy()
check(copy.id != c3.id and copy.name == c3.name and copy.properties == c3.properties, "Chart.copy()")
copy.properties["title"] = "changed"
copy.dialog_pages[0].content = "changed"
check(c3.properties["title"] == "T" and c3.dialog_pages[0].content == "<xswt/>", "a chart copy does not share contents with the original")
folder_copy = f2.copy()
original_ids = {i.id for i in a.collect_items(f2)} | {f2.id}
copy_ids = {i.id for i in a.collect_items(folder_copy)} | {folder_copy.id}
check(len(a.collect_items(folder_copy)) == len(a.collect_items(f2)) and not (original_ids & copy_ids), "Folder.copy() is deep, with new IDs")
a.insert_item(folder_copy)

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("PASS")
