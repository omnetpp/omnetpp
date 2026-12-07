"""
This module contains the `Workspace` class, an abstraction of an IDE
workspace: it maps workspace paths, such as the inputs of an analysis, to
filesystem paths, and finds the project that a file belongs to. The class
is also available as `omnetpp.scave.analysis.Workspace`.
"""

import logging
import os
import xml.dom.minidom as minidom
import omnetpp.scave.impl.results_nativemodule as results_module

__all__ = ["Workspace"]

logger = logging.getLogger(__name__)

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

    def expand_input_pattern(self, pattern, wd):
        """
        Returns the result files that an input pattern of an analysis stands
        for at the moment, as a sorted list of filesystem paths. The pattern
        is a workspace path (see `to_filesystem_path()`), or a path relative to
        `wd`, the directory of the analysis file; it may name a file or a
        directory, or be a glob pattern. Raises RuntimeError if the project of
        a workspace path cannot be located.
        """
        fs_pattern = self.to_filesystem_path(pattern)
        return results_module.expand_input_pattern(os.path.join(wd, fs_pattern))

    def __repr__(self):
        return f"Workspace(workspace_dir='{self.workspace_dir}', project_locations={self.project_locations})"
