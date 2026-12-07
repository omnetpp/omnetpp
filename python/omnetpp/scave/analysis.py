"""
This module allows reading, writing, creating and editing
OMNeT++ Analysis (.anf) files, querying their contents, and
running the charts scripts they contain. The main user of this
module is `opp_charttool`.
"""

import logging
import os
import re
import sys
import shutil
import tempfile
import importlib
import xml.dom.minidom as minidom # not ElementTree: it merges CDATA sections with the text around them
from xml.dom import Node
import matplotlib as mpl
import matplotlib.pyplot as plt
import omnetpp.scave.impl.results_nativemodule as results_module
import omnetpp.scave.impl.chart_charttool as chart_module
import omnetpp.scave.utils as utils
from omnetpp.scave.chartproperties import PropertyInfo, PropertyError, collect_property_info, check_dialog_page_content
from omnetpp.scave.workspace import Workspace # defined there; also available from this module, as before

from ._version import __version__

logger = logging.getLogger(__name__)

_real_show = plt.show

def _fake_show(*args, **kwargs):
    global _show_called
    _real_show(*args, **kwargs)
    _show_called = True

plt.show = _fake_show

# What Analysis.check_inputs() last loaded into the results module, as an
# (analysis, its inputs then) pair, or None if something else has loaded
# inputs since. Analysis.check_chart() counts results in the loaded inputs,
# so it needs them to be those of its analysis.
_checked_inputs = None

_next_id = 0

def _make_id(id_attr:str):
    global _next_id
    try:
        id = None if id_attr is None else int(id_attr)
    except:
        raise RuntimeError(f"Wrong Chart or Folder id '{id_attr}': IDs are expected to be numeric strings")

    if id is None:
        id = _next_id
        _next_id += 1
    else:
        _reserve_ids_up_to(id)
    return str(id)

def _reserve_ids_up_to(max_id:int):
    """Makes sure that new IDs will be larger than max_id."""
    global _next_id
    if _next_id <= max_id:
        _next_id = max_id + 1

# XML helpers for loading and saving. The output imitates what the IDE writes
# (AnalysisSaver.java, serialized by the JDK's XML serializer with indentation):
# see `Analysis.to_anf_string()`.

def _get_attr(element, name):
    """Returns the value of the attribute, or None if the element does not have it."""
    return element.getAttribute(name) if element.hasAttribute(name) else None

def _child_elements(element, tag=None):
    """Returns the child elements, optionally only those with the given tag."""
    return [node for node in element.childNodes if node.nodeType == Node.ELEMENT_NODE and (tag is None or node.tagName == tag)]

def _get_content(element):
    """
    Returns the content of a <script> or <dialogPage> element. If the element
    has CDATA sections, only they count, so the indentation around them is not
    included; otherwise it is the whole text.
    """
    cdata = [node.data for node in element.childNodes if node.nodeType == Node.CDATA_SECTION_NODE]
    if cdata:
        return "".join(cdata) # a "]]>" in the text is split across two sections
    return "".join(node.data for node in element.childNodes if node.nodeType == Node.TEXT_NODE)

_INVALID_XML_CHARS = re.compile('[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')

_ATTR_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '\t': '&#9;', '\n': '&#10;', '\r': '&#13;' }

def _check_xml_chars(text):
    m = _INVALID_XML_CHARS.search(text)
    if m:
        raise ValueError(f"Character U+{ord(m.group()):04X} cannot be stored in an XML file: {text!r}")

def _escape_attr(value):
    # like the JDK serializer: characters outside the BMP become character references
    value = str(value)
    _check_xml_chars(value)
    return re.sub('[&<>"\t\n\r]|[\U00010000-\U0010ffff]', lambda m: _ATTR_ESCAPES.get(m.group()) or f"&#{ord(m.group())};", value)

def _cdata(text):
    _check_xml_chars(text)
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"

def _serialize_element(out, element, depth):
    """
    Appends the element to the `out` list of strings. `element` is a (tag, attrs,
    body) tuple, where body is a list of elements, or a string (written as CDATA),
    or None. Attributes whose value is None are omitted. Attributes are written
    sorted by name, as the IDE's DOM keeps them sorted.
    """
    tag, attrs, body = element
    indent = "    " * depth
    start_tag = indent + "<" + tag + "".join(f' {name}="{_escape_attr(value)}"' for name, value in sorted(attrs.items()) if value is not None)
    if isinstance(body, str) and body:
        out.append(f"{start_tag}>{_cdata(body)}</{tag}>\n")
    elif isinstance(body, list) and body:
        out.append(start_tag + ">\n")
        for child in body:
            _serialize_element(out, child, depth + 1)
        out.append(f"{indent}</{tag}>\n")
    else:
        out.append(start_tag + "/>\n")

class DialogPage:
    """
    Represents a dialog page in a `Chart`. Dialog pages have an ID, a label
    (which the IDE displays on the page's tab in the *Chart Properties* dialog),
    and XSWT content (which describes the UI controls on the page).
    """
    def __init__(self, id:str=None, label:str="", content:str=""):
        self.id = id
        self.label = label
        self.content = content

class Chart:
    """
    Represents a chart in an `Analysis`. Charts have an ID, a name, a chart script
    (a Python script that mainly uses Pandas and the `omnetpp.scave.*` modules),
    dialog pages (which make up the contents of the Chart Properties dialog in the IDE),
    and properties (which are what the *Chart Properties* dialog in the IDE edits).
    """
    def __init__(self, id:str=None, name:str="", type:str="MATPLOTLIB", template:str=None, icon:str=None, script:str="", dialog_pages=list(), properties=dict(), created_with:str=None, result_types:str=None):
        assert type in ["MATPLOTLIB", "BAR", "LINE", "HISTOGRAM"]
        self.id = _make_id(id)
        self.name = name
        self.type = type

        self.template = template
        self.icon = icon
        self.script = script
        self.dialog_pages = dialog_pages.copy()
        self.properties = properties.copy()
        self.created_with = created_with
        self.result_types = result_types # comma-separated list, as in the template, e.g. "scalar,vector"


    def copy(self):
        """
        Returns a copy of the chart with a new ID. The copy is not part of
        any Analysis.
        """
        return Chart(name=self.name, type=self.type, template=self.template, icon=self.icon, script=self.script,
                     dialog_pages=[DialogPage(page.id, page.label, page.content) for page in self.dialog_pages],
                     properties=self.properties, created_with=self.created_with, result_types=self.result_types)

    def get_property_info(self):
        """
        Returns the description of the properties that the dialog pages of
        the chart define, as an ordered dictionary of property name to
        `PropertyInfo`. See `collect_property_info()`.
        """
        return collect_property_info(self.dialog_pages)

    def get_non_default_properties(self):
        """
        Returns the properties of the chart whose value differs from the default
        in the chart's dialog pages, and those that the dialog pages do not define
        (see `get_undefined_properties()`), as a dictionary. Push buttons (e.g.
        "simplify") are left out: the IDE stores a value for them, but it means
        nothing.
        """
        infos = self.get_property_info()
        return { key: value for key, value in self.properties.items()
                 if key not in infos or (infos[key].kind != "action" and not infos[key].is_default(value)) }

    def get_undefined_properties(self):
        """
        Returns the keys of the properties of the chart that its dialog pages do
        not define. Such a property has no default, label or type, and cannot be
        edited in the IDE; it may be left over from an older version of the
        chart's template, or be one that only the chart script uses.
        """
        infos = self.get_property_info()
        return [key for key in self.properties if key not in infos]

    def check_property_assignments(self, assignments):
        """
        Checks property values to be set in a chart (a dictionary) against the
        dialog pages of the chart, which is what the IDE edits: a key must be a
        property that the dialog pages define or the chart already has, and the
        value must be one that the control of the property can hold (see
        `PropertyInfo.validate()`). Raises `PropertyError` for the first one that
        is not.
        """
        infos = self.get_property_info()
        for key, value in assignments.items():
            if key in infos:
                try:
                    infos[key].validate(value)
                except ValueError as e:
                    raise PropertyError(str(e), key, "invalid") from None
            elif key not in self.properties:
                raise PropertyError(f"the chart has no property '{key}', and its dialog pages do not define one", key, "undefined", infos.keys())

    def get_default_property_values(self, keys=None, skip=()):
        """
        Returns the default values of properties of the chart, from its dialog
        pages, as a dictionary; `self.properties.update()` with it resets them.

        With `keys`, returns the defaults of those properties; raises
        `PropertyError` if the dialog pages do not define one of them, as it has
        no default then. Without `keys`, returns the defaults of all properties of
        the chart whose value is not the default already, except those in `skip`.
        Properties that the dialog pages do not define are left out (see
        `get_undefined_properties()`), and so are push buttons, which have no
        value to reset.
        """
        infos = self.get_property_info()
        if keys is None:
            return { key: info.default for key, info in infos.items()
                     if key in self.properties and key not in skip and info.kind != "action" and not info.is_default(self.properties[key]) }
        for key in keys:
            if key not in infos:
                raise PropertyError(f"property '{key}' has no default, the dialog pages of the chart do not define it", key, "no_default", infos.keys())
        return { key: infos[key].default for key in keys }

    def check_property_removal(self, keys, allow_defined=False):
        """
        Checks that the given properties can be removed from the chart: the chart
        must have them, and unless `allow_defined` is set, its dialog pages must
        not define them, because the chart script may fail without a property
        that it expects (such a property can be reset instead, see
        `get_default_property_values()`). Raises `PropertyError` for the first
        one that cannot be removed.
        """
        infos = self.get_property_info()
        for key in keys:
            if key not in self.properties:
                raise PropertyError(f"the chart has no property '{key}'", key, "missing", self.properties.keys())
            if key in infos and not allow_defined:
                raise PropertyError(f"property '{key}' is defined by the dialog pages of the chart, and the chart script may fail without it", key, "defined")

    def add_missing_properties(self, defaults, skip=()):
        """
        Adds the properties in `defaults` (a dictionary) that the chart does not
        have yet, except those whose keys are in `skip`. Returns the properties
        added, as a dictionary.
        """
        added = { key: value for key, value in defaults.items() if key not in self.properties and key not in skip }
        self.properties.update(added)
        return added

    def __repr__(self):
        return f"Chart(type='{self.type}',name='{self.name}',id={self.id})"

class Folder:
    """
    Represents a folder in an `Analysis`. Folders may contain charts and further folders.
    """
    def __init__(self, id:str=None, name:str="", items=None):
        self.id = _make_id(id)
        self.name = name
        self.items = [] if items is None else items

    def __iter__(self):
        return iter(self.items)

    def __len__(self):
        return len(self.items)

    def copy(self):
        """
        Returns a deep copy of the folder: the folder and everything in it
        get new IDs. The copy is not part of any Analysis.
        """
        return Folder(name=self.name, items=[item.copy() for item in self.items])

    def __repr__(self):
        return f"Folder(name='{self.name}', {len(self.items)} items)"

_RESULT_TYPE_NAMES = { # singular, plural
    "parameter": ("parameter", "parameters"),
    "scalar": ("scalar", "scalars"),
    "vector": ("vector", "vectors"),
    "statistics": ("statistic", "statistics"),
    "histogram": ("histogram", "histograms"),
}

def format_counts(counts):
    """
    Formats result counts by type (a dictionary, as `count_items()` of the
    results module returns it) as text, e.g. '42 scalars, 1 vector'; the types
    with a zero count are left out.
    """
    return ", ".join(f"{n} {_RESULT_TYPE_NAMES[type][0 if n == 1 else 1]}" for type, n in counts.items() if n > 0)

class Finding:
    """
    One thing found by a check. Attributes:

    - `level` (string): "error": the chart cannot run; "warning": the chart
      probably shows nothing, or not what was meant; "note": worth knowing,
      but usually fine.
    - `code` (string): Identifies the kind of the finding, for callers that
      treat some kinds specially: "unresolved_input", "no_matching_files",
      "load_error", "template_missing", "undefined_property",
      "invalid_property_value", "invalid_filter", "no_results",
      "no_plotted_results", "ignored_results".
    - `message` (string): The finding as text; it does not name its subject.
    - `detail` (string or None): For the findings that report an underlying
      error ("unresolved_input", "load_error"), the text of that error, which `message`
      also contains. It lets a caller word the finding in its own way.
    """
    def __init__(self, level, code, message, detail=None):
        self.level = level
        self.code = code
        self.message = message
        self.detail = detail

    def __repr__(self):
        return f"Finding({self.level!r}, {self.code!r}, {self.message!r})"

class CheckResult:
    """
    The result of checking one input pattern or one chart. Attributes:

    - `summary` (string): What was found if all is well, e.g. "the filter
      matches 42 scalars"; or None.
    - `findings` (list of `Finding`)
    """
    LEVELS = ("error", "warning", "note")

    def __init__(self):
        self.summary = None
        self.findings = []

    def add(self, level, code, message, detail=None):
        assert level in CheckResult.LEVELS
        self.findings.append(Finding(level, code, message, detail))

    def __repr__(self):
        return f"CheckResult(summary={self.summary!r}, findings={self.findings})"

class Analysis:
    """
    Represents an OMNeT++ Analysis, i.e. the contents of an  `anf` file. Methods
    allow reading/writing `anf` files, and running the charts in them for interactive
    display, image/data export or other side effects.
    """
    def __init__(self, inputs=None, items=None):
        self.inputs = [] if inputs is None else inputs
        self.root_folder = Folder(items=items)

    @staticmethod
    def from_anf_file(anf_file_name):
        """
        Reads the given anf file and returns its content as an `Analysis` object.
        """
        try:
            analysis = minidom.parse(anf_file_name).documentElement

            # must come before the version check: legacy files have no "version" attribute
            if analysis.namespaceURI == 'http://www.omnetpp.org/omnetpp/scave':
                raise RuntimeError(f"This file was created with an older version of OMNeT++ (one before 6.0) and cannot be "
                                  + "loaded by this tool. The IDE might be able to open it and convert it to the new format.")

            if analysis.tagName != "analysis":
                raise RuntimeError(f"Not an analysis file: the root element is <{analysis.tagName}>, expected <analysis>")

            version = _get_attr(analysis, 'version')
            if version != "2":
                raise RuntimeError(f"Unsupported analysis file version: \"{version}\" (only \"2\" is supported).")

            # Item IDs must be unique within the file. As in the IDE (AnalysisItem.setIdIfUnique()),
            # an item with a missing or duplicate ID gets a new one. New IDs are assigned
            # above all IDs in the file, so they cannot clash with an item that comes later.
            def numeric_id(item_elem):
                try:
                    return int(_get_attr(item_elem, 'id'))
                except (TypeError, ValueError):
                    return None # missing, or invalid (_make_id() reports it)

            item_elems = analysis.getElementsByTagName('chart') + analysis.getElementsByTagName('folder')
            numeric_ids = [id for id in map(numeric_id, item_elems) if id is not None]
            if numeric_ids:
                _reserve_ids_up_to(max(numeric_ids))
            used_ids = set()

            def unique_id(item_elem):
                id = numeric_id(item_elem)
                if id is None:
                    return _get_attr(item_elem, 'id')
                if id in used_ids:
                    return None
                used_ids.add(id)
                return str(id)

            def make_items(container_elem):
                items = list()
                for child_elem in _child_elements(container_elem):
                    if child_elem.tagName == 'folder':
                        items.append(make_folder(child_elem))
                    elif child_elem.tagName == 'chart':
                        items.append(make_chart(child_elem))
                return items

            def make_folder(folder_elem):
                return Folder(
                    id = unique_id(folder_elem),
                    name = _get_attr(folder_elem, 'name'),
                    items = make_items(folder_elem))

            def make_chart(chart_elem):
                script_elems = _child_elements(chart_elem, 'script')
                script = _get_content(script_elems[0]) if script_elems else ""
                dialog_pages = [ DialogPage(id = _get_attr(dp, 'id'), label = _get_attr(dp, 'label'), content = _get_content(dp)) for dp in _child_elements(chart_elem, 'dialogPage') ]
                props = { _get_attr(p, 'name') : _get_attr(p, 'value') for p in _child_elements(chart_elem, 'property') }

                return Chart(
                    id = unique_id(chart_elem),
                    type = _get_attr(chart_elem, 'type'),
                    name = _get_attr(chart_elem, 'name'),
                    template = _get_attr(chart_elem, 'template'),
                    icon = _get_attr(chart_elem, 'icon'),
                    script = script,
                    dialog_pages = dialog_pages,
                    properties = props,
                    created_with = _get_attr(chart_elem, 'createdWith'),
                    result_types = _get_attr(chart_elem, 'resultTypes'))

            inputs = [_get_attr(input_elem, 'pattern') for inputs_elem in _child_elements(analysis, 'inputs') for input_elem in _child_elements(inputs_elem, 'input')]
            charts_elems = _child_elements(analysis, 'charts')
            items = make_items(charts_elems[0]) if charts_elems else []
            return Analysis(inputs, items)

        except Exception as e:
            raise RuntimeError(f"Error loading analysis file \"{anf_file_name}\"") from e

    def collect_charts(self, folder=None):
        """
        Collects and returns a list of all charts in the specified folder, or
        in this Analysis if no folder is given.
        """
        if folder is None:
            folder = self.root_folder
        charts = list()
        for item in folder:
            if type(item) == Chart:
                charts.append(item)
            elif type(item) == Folder:
                charts += self.collect_charts(item)

        return charts

    def get_item_path(self, item):
        """
        Returns the path of the item (Chart or Folder) within the Analysis
        as list of path segments (Folder items). The returned list includes
        both the root folder of the Analysis and the item itself. If the
        item is not part of the Analysis, None is returned.
        """
        def find(item, folder):
            for child in folder:
                if child == item:
                    return [ folder, item ]
                elif type(child) == Folder:
                    path = find(item, child)
                    if path is not None:
                        return [ folder ] + path
            return None
        # Perform a search for the item in the Analysis. If this ever becomes
        # a performance bottleneck (doubtful), it can be fixed by introducing
        # a cache (child->parent dictionary) which is rebuilt once an
        # inconsistency is detected.
        return find(item, self.root_folder)

    def get_item_path_as_string(self, item, separator=" / "):
        """
        Returns the path of the item (Chart or Folder) within the Analysis as a
        string. Segments are joined with the given separator. The returned
        string includes the item name itself, but not the root folder (i.e. for
        items in the root folder, the path string equals to the item name). If
        the item is not part of the Analysis, None is returned.
        """
        path = self.get_item_path(item)
        if path is None:
            return None
        return " / ".join([ segment.name for segment in path[1:] ])

    def collect_items(self, folder=None):
        """
        Returns all charts and folders in the specified folder, or in this
        Analysis if no folder is given, recursively, in document order (a
        folder comes before its contents).
        """
        if folder is None:
            folder = self.root_folder
        items = list()
        for item in folder:
            items.append(item)
            if type(item) == Folder:
                items += self.collect_items(item)
        return items

    def collect_folders(self, folder=None):
        """
        Returns all folders in the specified folder, or in this Analysis if no
        folder is given, recursively, in document order.
        """
        return [item for item in self.collect_items(folder) if type(item) == Folder]

    def find_item(self, id):
        """
        Returns the chart or folder with the given ID (a string or an int), or
        None if there is no such item in this Analysis.
        """
        id = str(id)
        for item in self.collect_items():
            if item.id == id:
                return item
        return None

    def get_parent(self, item):
        """
        Returns the folder that contains the item. For items at the top level,
        this is `root_folder`. Raises ValueError if the item is not part of this
        Analysis.
        """
        return self._get_path_checked(item)[-2]

    def insert_item(self, item, folder=None, before=None):
        """
        Inserts a chart or folder that is not yet part of this Analysis. It is
        inserted into `folder` (default: the folder of `before` if given,
        otherwise `root_folder`), before the item `before` (default: at the
        end). Raises ValueError if the item is already part of this Analysis,
        if it would introduce a duplicate ID, if `folder` is not part of this
        Analysis, or if `before` is not in `folder`.
        """
        if type(item) not in (Chart, Folder):
            raise TypeError(f"Only charts and folders can be inserted into an Analysis, not {item!r}")
        if item is self.root_folder or self.get_item_path(item) is not None:
            raise ValueError(f"{item!r} is already part of the Analysis")
        new_ids = [item.id] + ([i.id for i in self.collect_items(item)] if type(item) == Folder else [])
        existing_ids = {i.id for i in self.collect_items()}
        clashing_ids = [id for id in new_ids if id in existing_ids]
        if clashing_ids:
            raise ValueError(f"Cannot insert {item!r}: ID(s) already used in the Analysis: {', '.join(clashing_ids)}")
        folder, index = self._resolve_position(folder, before)
        folder.items.insert(index, item)

    def remove_item(self, item):
        """
        Removes the chart or folder (with its contents) from this Analysis.
        Raises ValueError if the item is not part of this Analysis.
        """
        self.get_parent(item).items.remove(item)

    def move_item(self, item, folder=None, before=None):
        """
        Moves a chart or folder within this Analysis: into `folder` (default:
        the folder of `before` if given, otherwise `root_folder`), before the
        item `before` (default: at the end). Raises ValueError if the item is
        not part of this Analysis, or if the move would put a folder into
        itself or into one of its subfolders, or if `before` is the item itself
        or is not in `folder`.
        """
        self._get_path_checked(item)
        if before is item:
            raise ValueError(f"Cannot move {item!r} before itself")
        target_folder = folder if folder is not None else self.get_parent(before) if before is not None else self.root_folder
        if type(item) == Folder and (target_folder is item or self._get_path_checked(target_folder, allow_root=True).count(item) > 0):
            raise ValueError(f"Cannot move {item!r} into itself or into one of its subfolders")
        self._resolve_position(folder, before) # validate before changing anything
        self.remove_item(item)
        folder, index = self._resolve_position(folder, before) # the index may have changed by the removal
        folder.items.insert(index, item)

    def _get_path_checked(self, item, allow_root=False):
        if allow_root and item is self.root_folder:
            return [self.root_folder]
        path = self.get_item_path(item)
        if path is None:
            raise ValueError(f"{item!r} is not part of the Analysis")
        return path

    def _resolve_position(self, folder, before):
        """Helper for insert_item() and move_item(): returns (folder, index)."""
        if folder is None:
            folder = self.get_parent(before) if before is not None else self.root_folder
        self._get_path_checked(folder, allow_root=True)
        if type(folder) != Folder:
            raise ValueError(f"{folder!r} is not a folder")
        if before is None:
            return folder, len(folder.items)
        for index, child in enumerate(folder.items):
            if child is before:
                return folder, index
        raise ValueError(f"{before!r} is not in folder {folder!r}")

    def run_chart(self, chart, wd, workspace, extra_props=dict(), show=False, suppress_print=False):
        """
        Runs a chart script with the given working directory, workspace, and extra
        properties in addition to the chart's properties. If `show=True`, it calls
        `plt.show()` if it was not already called by the script.
        """
        assert(os.path.isabs(wd))

        # TODO: use contextlib.chdir once Python 3.11 is the minimum
        od = os.getcwd()

        try:
            os.chdir(wd)
            # set up state in 'results' module
            fs_inputs = [ workspace.to_filesystem_path(i) for i in self.inputs ]
            global _checked_inputs
            _checked_inputs = None
            results_module.set_inputs(fs_inputs)
        finally:
            os.chdir(od)

        # set up state in 'chart' module
        chart_module.name = chart.name
        chart_module.chart_type = chart.type
        chart_module.properties.clear()
        chart_module.properties.update(chart.properties)
        chart_module.properties.update(extra_props)

        plt.clf()
        utils._clear_exported_files()

        global _show_called
        _show_called = False

        orig_sys_path = sys.path.copy()
        orig_rcparams = mpl.rcParams.copy()

        try:
            os.chdir(wd)
            sys.path.insert(1, wd)

            # The project is only needed for its Python modules (and those of
            # the projects it references), so a chart can run without one.
            project = workspace.find_enclosing_project(wd, required=False)
            refprojs = workspace.get_all_referenced_projects(project, True) if project else []

            for rp in refprojs:
                sys.path.insert(1, workspace.get_project_location(rp) + "/python")

            context = { "exit": sys.exit }
            if suppress_print:
                def noop(*args, **kwargs):
                    pass
                context["print"] = noop

            try:
                exec(chart.script, context)
            except ImportError as e:
                if project:
                    raise
                raise ImportError(f"{e} (note: the analysis file is not in an IDE project, so no 'python' directory of a project was searched for modules)") from e
            if show and not _show_called:
                plt.show()
        except SystemExit as se:
            if se.code != 0:
                raise RuntimeError("Chart script exited with code " + str(se.code))
        finally:
            os.chdir(od)
            sys.path = orig_sys_path
            mpl.rcParams.clear()
            mpl.rcParams.update(orig_rcparams)


    def export_image(self, chart, wd, workspace, format="svg", target_folder=None, filename=None, width=None, height=None, dpi=300, enforce=True, extra_props=dict(), suppress_print=False):
        """
        Runs a chart script for image export. This method just calls `run_chart()`
        with extra properties that instruct the chart script to perform image export.
        (It is assumed that the chart script invokes `utils.export_image_if_needed()`
        or implements equivalent functionality).

        Returns the name of the file where the chart is expected to put the
        image, or None if `enforce=False` and there is no such file. The file
        may be one left there earlier: `utils.get_exported_files()` tells which
        files this run wrote.
        """
        props = dict()
        props.update(chart.properties)
        props.update(extra_props)

        props['export_image'] = "true"
        if format:
            props['image_export_format'] = str(format)
        if target_folder:
            props['image_export_folder'] = str(target_folder)
        if filename:
            props['image_export_filename'] = str(filename)
        if width:
            props['image_export_width'] = str(width)
        if height:
            props['image_export_height'] = str(height)
        if dpi:
            props['image_export_dpi'] = str(dpi)

        # have to reload these modules, otherwise some charts are not entirely
        # reproducible, elements can be shifted around by about 1 pixel
        importlib.reload(mpl)
        importlib.reload(plt)
        mpl.use(utils._get_mpl_backend_for_image_format(str(format)))

        self.run_chart(chart, wd, workspace, extra_props=props, show=False, suppress_print=suppress_print)

        fname = utils.get_image_export_filepath(dict(chart.properties, **props))
        fname = os.path.join(wd, fname)
        return self._check_file_created(fname, "image", enforce)

    def export_data(self, chart, wd, workspace, format="csv", target_folder=None, filename=None, enforce=True, extra_props=dict(), suppress_print=False):
        """
        Runs a chart script for data export. This method just calls `run_chart()`
        with extra properties that instruct the chart script to perform data export.
        (It is assumed that the chart script invokes `utils.export_data_if_needed()`
        or implements equivalent functionality).

        Returns the name of the file where the chart is expected to put the
        data, or None if `enforce=False` and there is no such file. The file
        may be one left there earlier: `utils.get_exported_files()` tells which
        files this run wrote.
        """
        props = dict()
        props.update(extra_props)

        props['export_data'] = "true"
        if format:
            props['data_export_format'] = str(format)
        if target_folder:
            props['data_export_folder'] = str(target_folder)
        if filename:
            props['data_export_filename'] = str(filename)

        self.run_chart(chart, wd, workspace, extra_props=props, show=False, suppress_print=suppress_print)

        fname = utils.get_data_export_filepath(dict(chart.properties, **props))
        fname = os.path.join(wd, fname)
        return self._check_file_created(fname, "data", enforce)

    def _check_file_created(self, fname, what, enforce):
        if not os.path.isfile(fname):
            msg = f"Chart script silently failed to create {what} file '{fname}'"
            if enforce:
                raise RuntimeError(msg)
            else:
                logger.warning(msg)
                return None
        return fname

    def check_inputs(self, wd, workspace):
        """
        Checks the inputs of the analysis without running a chart: whether they
        match result files. It also loads them into the results module, as
        running a chart does; `wd` is the directory of the analysis file, which
        relative input patterns are relative to. Returns a
        (`CheckResult`, file count or None) pair for each input pattern, in the
        order of `inputs`. The count is None if the pattern is a
        workspace path that could not be resolved.

        Call it before `check_chart()`, which counts results in the loaded inputs,
        and again after running a chart or changing `inputs`.
        """
        global _checked_inputs
        _checked_inputs = None
        results = []
        old_dir = os.getcwd()
        os.chdir(wd)
        try:
            results_module.set_inputs([])
            for pattern in self.inputs:
                result = CheckResult()
                try:
                    fs_pattern = workspace.to_filesystem_path(pattern)
                except Exception as e:
                    result.add("error", "unresolved_input", f"cannot resolve the workspace path: {e}", detail=str(e))
                    results.append((result, None))
                    continue
                files = results_module.expand_input_pattern(fs_pattern)
                if files:
                    result.summary = f"{len(files)} result file(s)"
                else:
                    result.add("warning", "no_matching_files", "matches no result files")
                try:
                    results_module.add_inputs(fs_pattern)
                except Exception as e:
                    result.add("error", "load_error", f"cannot load the result files: {e}", detail=str(e))
                results.append((result, len(files)))
        finally:
            os.chdir(old_dir)
        _checked_inputs = (self, list(self.inputs))
        return results

    def check_chart(self, chart, templates=None):
        """
        Checks a chart of the analysis without running it: its properties
        against its dialog pages, and its filter against the inputs that
        `check_inputs()` has loaded (call that first).
        If `templates` (a dictionary, as `load_chart_templates()` returns it) is
        given, a chart whose template is not among them gets a warning. Returns a
        (`CheckResult`, counts or None) pair; the counts are the number of results
        that the filter of the chart matches, by result type, or None if the chart
        has no filter or the filter is invalid.

        Raises RuntimeError if the inputs in the results module are not those
        that `check_inputs()` of this analysis loaded: it was not called, or a
        chart was run, the inputs of another analysis were checked, or `inputs`
        was changed since. The counts would be those of other result files then.
        A chart script or other code that loads inputs through
        `omnetpp.scave.results` directly is not noticed.
        """
        if _checked_inputs is None or _checked_inputs[0] is not self or _checked_inputs[1] != self.inputs:
            raise RuntimeError("check_chart(): check_inputs() of this analysis must be called first, and again after running a chart, checking another analysis, or changing the inputs")
        result = CheckResult()
        if templates is not None and chart.template and chart.template not in templates:
            result.add("warning", "template_missing", f"its chart template '{chart.template}' is not available")

        # properties: values that the IDE's dialog could not hold are warnings, not
        # errors, because the scripts may still accept them; keys that the dialog
        # pages do not define are only notes, because they are harmless: e.g. set
        # for the script only, or left over from an older template.
        # "include_fields" is exempt: the IDE sets it in every chart it creates
        # from the data browser, whatever the template.
        infos = chart.get_property_info()
        for key, value in chart.properties.items():
            if key == "include_fields" and key not in infos:
                continue
            if key not in infos:
                result.add("note", "undefined_property", f"property '{key}' is not defined by the chart's dialog pages, it cannot be edited in the IDE")
            elif infos[key].kind != "action": # push buttons have no meaningful value
                try:
                    infos[key].validate(value)
                except ValueError as e:
                    result.add("warning", "invalid_property_value", f"{e}; the chart's dialog cannot hold this value")

        if "filter" not in chart.properties:
            result.summary = "no filter property, the results the script uses are not checked"
            return result, None
        include_fields = chart.properties.get("include_fields") == "true"
        try:
            counts = results_module.count_items(chart.properties["filter"], include_fields=include_fields)
        except Exception as e:
            result.add("error", "invalid_filter", f"invalid filter: {e}")
            return result, None

        # the result types that the chart plots; legacy charts do not say
        plotted_types = [t for t in (chart.result_types or "").split(",") if t in counts]
        ignored_types = [t for t in counts if t not in plotted_types]
        if include_fields: # the fields of statistics and histograms are plotted as scalars
            ignored_types = [t for t in ignored_types if t not in ("statistics", "histogram")]
        plotted = { t: counts[t] for t in plotted_types } if plotted_types else counts
        ignored = { t: counts[t] for t in ignored_types } if plotted_types else {}
        if sum(counts.values()) == 0:
            result.add("warning", "no_results", "the filter matches no results")
        elif sum(plotted.values()) == 0:
            result.add("warning", "no_plotted_results", f"the filter matches no {' or '.join(_RESULT_TYPE_NAMES[t][1] for t in plotted_types)}, which this chart plots, only {format_counts(counts)}")
        else:
            result.summary = f"the filter matches {format_counts(plotted)}"
            if sum(ignored.values()) > 0:
                result.add("note", "ignored_results", f"the filter also matches {format_counts(ignored)}, which this chart does not plot")
        return result, counts

    def to_anf_file(self, filename, atomic=False):
        """
        Saves the analysis to the given .anf file. The file content is the same
        as what the IDE would write (see `to_anf_string()`).

        With `atomic=True`, the content is written into a temporary file in the
        same directory, which is then renamed over the target, so an
        interrupted write cannot leave a truncated file. The permissions of an
        existing file are kept, and a symbolic link is followed, not replaced.
        Use it when overwriting a file that is worth keeping.
        """
        content = self.to_anf_string()
        if not atomic:
            with open(filename, 'w', encoding='utf-8', newline='\n') as f:
                f.write(content)
            return

        filename = os.path.realpath(filename)
        fd, temp_file = tempfile.mkstemp(dir=os.path.dirname(filename), prefix="." + os.path.basename(filename) + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
                f.write(content)
            if os.path.exists(filename):
                shutil.copymode(filename, temp_file)
            else:
                umask = os.umask(0)
                os.umask(umask)
                os.chmod(temp_file, 0o666 & ~umask) # mkstemp() creates the file with 0600
            os.replace(temp_file, filename)
        except BaseException:
            if os.path.exists(temp_file):
                os.unlink(temp_file)
            raise

    def to_anf_string(self):
        """
        Returns the analysis in the .anf file format, as a string. The output is
        the same as what the IDE writes (the format, the attribute order, the
        escaping, the indentation), so that if a file is loaded and saved again,
        only the changed parts differ. Lines are always terminated with LF.
        """
        def folder_element(folder):
            return ("folder", {"id": folder.id, "name": folder.name}, items_elements(folder.items))

        def chart_element(chart):
            attrs = {
                "id": chart.id,
                "name": chart.name,
                "template": chart.template,
                "type": chart.type,
                "icon": chart.icon,
                "resultTypes": chart.result_types,
                "createdWith": chart.created_with
            }
            children = [("script", {}, chart.script)]
            children += [("dialogPage", {"id": page.id, "label": page.label}, page.content) for page in chart.dialog_pages]
            children += [("property", {"name": key, "value": value}, None) for key, value in chart.properties.items()]
            return ("chart", attrs, children)

        def items_elements(items):
            elements = []
            for item in items:
                if type(item) == Chart:
                    elements.append(chart_element(item))
                elif type(item) == Folder:
                    elements.append(folder_element(item))
                else:
                    raise TypeError(f"Unexpected item in the Analysis: {item!r}")
            return elements

        inputs = ("inputs", {}, [("input", {"pattern": input}, None) for input in self.inputs])
        charts = ("charts", {}, items_elements(self.root_folder.items))
        analysis = ("analysis", {"version": "2"}, [inputs, charts])

        out = ['<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n']
        _serialize_element(out, analysis, 0)
        return "".join(out)

def load_anf_file(anf_file_name):
    """
    Reads the given anf file and returns its content as an `Analysis` object.
    This is synonym for `Analysis.from_anf_file()`.
    """
    return Analysis.from_anf_file(anf_file_name)
