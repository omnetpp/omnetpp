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
import importlib
import xml.dom.minidom as minidom # not ElementTree: it merges CDATA sections with the text around them
from xml.dom import Node
import matplotlib as mpl
import matplotlib.pyplot as plt
import omnetpp.scave.impl.results_nativemodule as results_module
import omnetpp.scave.impl.chart_charttool as chart_module
import omnetpp.scave.utils as utils

from ._version import __version__

logger = logging.getLogger(__name__)

_real_show = plt.show

def _fake_show(*args, **kwargs):
    global _show_called
    _real_show(*args, **kwargs)
    _show_called = True

plt.show = _fake_show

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

    def __repr__(self):
        return f"Folder(name='{self.name}', {len(self.items)} items)"

class Workspace:
    """
    This is an abstraction of an IDE workspace, and makes it possible to map
    workspace paths to filesystem paths. This is necessary because the inputs
    in the `Analysis` are workspace paths. The class tolerates if workspace
    metadata (the `.metadata` subdirectory) is missing; then it looks for projects
    in directories adjacent to other known projects.
    """
    def __init__(self, workspace_dir=None, project_locations=None):
        """
        Accepts the workspace location, plus a dict that contains the (absolute,
        or workspace-location-relative) location of projects by name. The latter is
        useful for projects that are NOT at the <workspace_dir>/<projectname> location.
        """
        if workspace_dir:
            if not os.path.isdir(workspace_dir):
                raise RuntimeError("Specified workspace directory doesn't exist, or is not a directory: " + workspace_dir)
            #if not os.path.isdir(workspace_dir + "/.metadata"):
            #   logger.warning("Directory does not look like a workspace (it has no .metadata subdirectory): " + workspace_dir)
            self.workspace_dir = os.path.abspath(workspace_dir)
        else:
            self.workspace_dir = None
        self.project_locations = project_locations or {}

    @staticmethod
    def find_workspace(dir=None):
        """
        Utility function: Find the IDE workspace directory searching from the
        given directory (or the current dir if not given) upwards. The workspace
        directory of the Eclipse-based IDE can be recognized by having a `.metadata`
        subdir. If the workspace is not found, None is returned.
        """
        if not dir:
            dir = os.getcwd()

        while True:
            if os.path.isdir(os.path.join(dir, ".metadata")):  # Eclipse metadata dir
                return dir
            parent_dir = os.path.dirname(dir)
            if parent_dir == dir:
                break
            dir = parent_dir
        return None

    @staticmethod
    def find_enclosing_project_location(file=None):
        """
        Utility function: Find the project directory searching from the
        given directory (or the current dir if not given) upwards. Project
        directories of the Eclipse-based IDE can be recognized by having a
        `.project` file in them.
        """
        dir = os.path.abspath(file) if file else os.getcwd()

        while True:
            if os.path.isfile(os.path.join(dir, ".project")):  # Eclipse project dir
                break
            parent_dir = os.path.dirname(dir)
            if parent_dir == dir:
                return None
            dir = parent_dir

        return dir

    def get_project_name(self, project_dir):
        """
        Returns the "real" name of the project from the `.project` (project
        description) file in the given project directory.
        """
        try:
            desc = os.path.join(project_dir, ".project")
            project_dom = minidom.parse(desc)
            names = [name.firstChild.nodeValue for name in project_dom.getElementsByTagName("name") if name.parentNode.tagName == "projectDescription"]
            return names[0] if names else None
        except Exception as e:
            raise RuntimeError("Missing or invalid .project file in " + project_dir) from e


    def find_enclosing_project(self, file=None, required=True):
        """
        Returns the name of the project that contains the given directory (or
        the current dir if not given). The project is, in this order:

        1. a project whose location is known (given to the constructor, or
           found earlier) and contains the directory;
        2. the directory with a `.project` file that is found by searching from
           the given directory upwards (this is how project directories of the
           Eclipse-based IDE can be recognized); the name of the project is
           read from that file;
        3. the subdirectory of the workspace directory that contains the given
           directory, as the IDE creates projects at
           `<workspace_dir>/<projectname>` by default.

        If both 1 and 2 find a project, the one deeper in the directory tree is
        returned (a project may be nested in the directory of another one).
        If no project is found, raises RuntimeError, or returns None if
        `required=False`.
        """
        dir = os.path.abspath(file) if file else os.getcwd()

        def is_within(location):
            try:
                return os.path.commonpath([dir, location]) == location
            except ValueError: # e.g. on different drives
                return False

        known = [(os.path.abspath(location), name) for name, location in self.project_locations.items()]
        known = [(location, name) for location, name in known if is_within(location)]
        known_location, known_name = max(known, key=lambda p: len(p[0])) if known else (None, None)

        project_dir = Workspace.find_enclosing_project_location(dir)
        if known_location and (not project_dir or len(known_location) >= len(os.path.abspath(project_dir))):
            return known_name
        if project_dir:
            name = self.get_project_name(project_dir)
            if name:
                self.project_locations[name] = project_dir
            return name

        if self.workspace_dir and dir != self.workspace_dir and is_within(self.workspace_dir):
            name = os.path.relpath(dir, self.workspace_dir).split(os.sep)[0]
            self.project_locations[name] = os.path.join(self.workspace_dir, name)
            return name

        if required:
            raise RuntimeError("Could not find enclosing project" + (f" for file '{file}'" if file else ""))
        return None

    def get_project_location(self, project_name):
        """
        Returns the location of the given workspace project in the filesystem path.
        """
        if project_name in self.project_locations:
            return self.project_locations[project_name]

        if self.workspace_dir and os.path.isdir(self.workspace_dir + "/.metadata"):
            # parse workspace metadata
            location_filename = self.workspace_dir + "/.metadata/.plugins/org.eclipse.core.resources/.projects/" + project_name + "/.location"
            if not os.path.isfile(location_filename):
                # Eclipse doesn't create a .location file if project's name equals its folder's name and it is at the default location
                location = os.path.join(self.workspace_dir, project_name)
            else:
                with open(location_filename, "rb") as locfile:
                    loc = locfile.read()
                    start = b"URI//file:"
                    locindex = loc.find(start) + len(start)
                    endindex = locindex + loc[locindex:].find(b"\0")
                    location = loc[locindex:endindex].decode("utf-8")
            if not os.path.isfile(location + "/.project"):
                raise RuntimeError(f"Cannot determine location for project '{project_name}' from Eclipse workspace data: stated location '{location}' is not valid")
        else:
            # no workspace metadata, look in other places
            workspace_candidates = [os.path.dirname(loc) for loc in self.project_locations.values()]
            if self.workspace_dir:
                workspace_candidates.insert(0, self.workspace_dir)
            workspace_candidates = list(set(workspace_candidates))  # filter out duplicates

            def get_project_name_or_none(location):
                try:
                    return self.get_project_name(location)
                except:
                    return None

            def find_project_in_any_of(workspace_candidates):
                for workspace_candidate in workspace_candidates:
                    for fname in os.listdir(workspace_candidate):
                        location = os.path.join(workspace_candidate, fname)
                        if get_project_name_or_none(location) == project_name:
                            return location
                return None

            location = find_project_in_any_of(workspace_candidates)
            if location is None or not os.path.isfile(location + "/.project"):
                raise RuntimeError(f"Cannot determine location for project '{project_name}': It is not next to any known project, and an Eclipse workspace is not available for more info")

        # cache and return result
        self.project_locations[project_name] = location
        return location

    def get_referenced_projects(self, project_name):
        """
        Returns a list of projects that are referenced by the given project.
        The references are in the `.project` file of the project; a project
        without that file (one known only from its location) has none.
        """
        project_file = self.get_project_location(project_name) + "/.project"
        if not os.path.isfile(project_file):
            return []
        try:
            project_dom = minidom.parse(project_file)
            return [ref.firstChild.nodeValue for ref in project_dom.getElementsByTagName("project")]
        except Exception as e:
            raise RuntimeError("Missing or invalid .project file: " + project_file) from e


    def get_all_referenced_projects(self, project_name, include_self=False):
        """
        Returns a list of projects that are referenced by the given project, even transitively.
        """
        result = [project_name] if include_self else []

        projs = self.get_referenced_projects(project_name)
        result += projs
        for proj in projs:
            result += self.get_all_referenced_projects(proj, False)

        return result

    def to_filesystem_path(self, wspath):
        """
        Translate workspace paths to filesystem path.
        """
        if wspath.startswith('/'):
            project_name,*rest = wspath[1:].split('/', 1)
            project_loc = self.get_project_location(project_name)
            if not os.path.isdir(project_loc):
                raise RuntimeError(f"Directory for project {project_name} doesn't exist (workspace dir not specified?): {project_loc}")
            return os.path.join(project_loc, *rest)
        else:
            return wspath # part is relative to current working directory

    def __repr__(self):
        return f"Workspace(workspace_dir='{self.workspace_dir}', project_locations={self.project_locations})"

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

    def to_anf_file(self, filename):
        """
        Saves the analysis to the given .anf file. The file content is the same
        as what the IDE would write (see `to_anf_string()`).
        """
        content = self.to_anf_string()
        with open(filename, 'w', encoding='utf-8', newline='\n') as f:
            f.write(content)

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
