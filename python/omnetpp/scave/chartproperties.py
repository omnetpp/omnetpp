"""
The properties of charts, as the dialog pages of a chart or of a chart template
define them. A dialog page is described in XSWT; each control with an ID edits
the property of that name.
"""

import types
import xml.etree.ElementTree as ET

__all__ = ["PropertyInfo", "PropertyError", "collect_property_info", "check_dialog_page_content"]

# When creating a chart, the IDE initializes many plot properties using default values
# from the PlotProperty class. Since we cannot access the Java class directly, here is
# a copy of those default values. Run PlotProperty.dump() to re-generate this list.
_plot_prop_defaults = {
    'Axes.Grid' : 'Major',
    'Axes.GridColor' : 'grey80',
    'Axis.Label.Font' : 'Arial-regular-8',
    'Axis.Title.Font' : 'Arial-regular-8',
    'Bar.Color' : 'grey80',
    'Bar.OutlineColor' : 'black',
    'Bar.Placement' : 'Aligned',
    'Bars.Baseline.Color' : 'grey80',
    'Bars.Baseline' : '0.0',
    'Hist.Bar' : 'Solid',
    'Hist.Color' : 'blue',
    'Hist.Cumulative' : 'false',
    'Hist.Density' : 'false',
    'Hist.ShowOverflowCell' : 'false',
    'Insets.BackgroundColor' : '#F6F5F4',
    'Insets.LineColor' : 'black',
    'Legend.Anchoring' : 'North',
    'Legend.Border' : 'false',
    'Legend.Display' : 'true',
    'Legend.Font' : 'Arial-regular-8',
    'Legend.Position' : 'Inside',
    'Line.Color' : 'blue',
    'Line.Display' : 'true',
    'Line.DrawStyle' : 'linear',
    'Line.Style' : 'solid',
    'Line.Width' : '1.5',
    'Plot.Antialias' : 'true',
    'Plot.BackgroundColor' : 'white',
    'Plot.Caching' : 'true',
    'Plot.Title.Color' : 'black',
    'Plot.Title.Font' : 'Arial-regular-10',
    'Plot.Title' : '',
    'Symbols.Size' : '4',
    'Symbols.Type' : 'Square',
    'X.Axis.Labels.Show' : 'true',
    'X.Axis.Log' : 'false',
    'X.Axis.Max' : 'Infinity',
    'X.Axis.Min' : '-Infinity',
    'X.Axis.Title.Show' : 'true',
    'X.Axis.Title' : '',
    'X.Label.RotateBy' : '0',
    'X.Label.Wrap' : 'true',
    'Y.Axis.Labels.Show' : 'true',
    'Y.Axis.Log' : 'false',
    'Y.Axis.Max' : 'Infinity',
    'Y.Axis.Min' : '-Infinity',
    'Y.Axis.Title.Show' : 'true',
    'Y.Axis.Title' : '',
}

_XSWT = '{http://sweet_swt.sf.net/xswt}'

class PropertyInfo:
    """
    Describes a chart property, as derived from the control that edits it in
    the chart's dialog pages (XSWT). Attributes:

    - `key` (string): The property name.
    - `default` (string): The default value.
    - `label` (string): The label of the control in the dialog, or None.
    - `kind` (string): One of "text", "multiline", "bool", "int", "number",
      "choice", "combo", "color", "font", "action". "number" is a decimal
      number (a spinner with decimal digits); "choice" means one of `choices`;
      "combo" means free text, with `choices` as suggestions; "action" is a
      push button (e.g. "Simplify"), whose property has no meaning.
    - `choices` (list of strings): For "choice" and "combo", or None. Entries
      that start with "$" are placeholders, e.g. `$itervarnames` stands for
      the names of the iteration variables in the results.
    - `minimum`, `maximum` (int or float): For "int" and "number", the
      allowed range, or None.
    - `syntax` (string): What the text means, if the dialog offers content
      assist for it: "filter" (a result filter expression), "vectorops",
      "matplotlibrc", "plotproperties", "columns"; or None.
    - `page` (string): The label of the dialog page.
    - `enabled_by` (string): The key of the checkbox that enables the
      control, or None.
    """
    def __init__(self, key, default="", label=None, kind="text", choices=None, minimum=None, maximum=None, syntax=None, page=None, enabled_by=None):
        self.key = key
        self.default = default
        self.label = label
        self.kind = kind
        self.choices = choices
        self.minimum = minimum
        self.maximum = maximum
        self.syntax = syntax
        self.page = page
        self.enabled_by = enabled_by

    def validate(self, value:str):
        """
        Raises ValueError if the value cannot be set in the control that edits
        this property. The default value is always accepted: it is what the
        IDE stores for a control the user has not changed, even if the control
        itself could not hold it (e.g. "" for a checkbox without a default).
        """
        if value == self.default:
            return
        if self.kind == "action":
            raise ValueError(f"'{self.key}' belongs to a button ({self.label or 'push button'}), it cannot be set")
        if self.kind == "bool" and value not in ("true", "false"):
            raise ValueError(f"'{self.key}' must be 'true' or 'false', not {value!r}")
        if self.kind in ("int", "number"):
            try:
                number = int(value) if self.kind == "int" else float(value)
            except ValueError:
                raise ValueError(f"'{self.key}' must be {'an integer' if self.kind == 'int' else 'a number'}, not {value!r}")
            if (self.minimum is not None and number < self.minimum) or (self.maximum is not None and number > self.maximum):
                raise ValueError(f"'{self.key}' must be between {self.minimum} and {self.maximum}, not {value!r}")
        if self.kind == "choice" and value not in self.choices and value != self.default:
            raise ValueError(f"'{self.key}' must be one of {', '.join(repr(c) for c in self.choices)}, not {value!r}")

    def is_default(self, value:str):
        """
        Whether the value is the default of the property. For a checkbox, ""
        (an untouched checkbox without a default) means the same as "false".
        """
        if self.kind == "bool":
            return (value or "false") == (self.default or "false")
        return value == self.default

    def __repr__(self):
        return f"PropertyInfo({self.key!r}, kind={self.kind!r})"

class PropertyError(ValueError):
    """
    A property of a chart cannot be set, reset or removed, because of what the
    dialog pages of the chart say about it. Attributes:

    - `key` (string): The property.
    - `problem` (string): "undefined": the dialog pages do not define the
      property and the chart does not have it, so it cannot be set;
      "invalid": the control of the property cannot hold the value;
      "no_default": the dialog pages do not define the property, so it has no
      default to reset to; "missing": the chart does not have the property, so
      it cannot be removed; "defined": the dialog pages define the property,
      so the chart script may fail without it.
    - `candidates` (list of strings): The keys among which a mistyped key
      should be looked for; empty if that does not apply.
    """
    def __init__(self, message, key, problem, candidates=()):
        super().__init__(message)
        self.key = key
        self.problem = problem
        self.candidates = list(candidates)

def collect_property_info(dialog_pages):
    """
    Returns the editable properties defined by the given dialog pages (a list
    of `DialogPage`, of a chart or a chart template), as an ordered dictionary
    of property name to `PropertyInfo`. See also `Chart.get_property_info()`
    and `ChartTemplate.get_property_info()`.
    """
    result = {}
    for page in dialog_pages:
        if not page.content.strip():
            continue # an empty page defines no properties
        root = ET.fromstring(page.content)
        parent_of = { child: parent for parent in root.iter() for child in parent }
        grid_labels = _find_grid_labels(root)
        for e in root.iter(): # document order
            key = e.attrib.get(_XSWT + 'id')
            if key is None:
                continue
            result[key] = PropertyInfo(key, default=_get_default(e, key), label=_get_label(e, grid_labels, parent_of),
                                       kind=_get_kind(e), choices=_get_choices(e), minimum=_get_spinner_limit(e, 'minimum'),
                                       maximum=_get_spinner_limit(e, 'maximum'), syntax=e.attrib.get(_XSWT + 'id.contentAssist'),
                                       page=page.label, enabled_by=e.attrib.get(_XSWT + 'id.enablerButton'))
    return result

def check_dialog_page_content(content):
    """
    Raises ValueError if the string is not the description of a dialog page
    (XSWT), as the `content` of a `DialogPage`. Empty content is accepted: it
    is a page without controls.
    """
    if not content.strip():
        return
    try:
        root = ET.fromstring(content)
        collect_property_info([types.SimpleNamespace(label="", content=content)]) # also reads the properties
    except Exception as e:
        raise ValueError(f"the content is not valid XSWT: {e}")
    if root.tag != "xswt":
        raise ValueError(f"the content is not XSWT: its root element is <{root.tag}>, not <xswt>")

def _get_default(e, key):
    default = e.attrib.get(_XSWT + 'id.default')
    if default is None:
        default = _plot_prop_defaults.get(key, "")
    return default

def _get_kind(e):
    style = e.attrib.get(_XSWT + 'style', '')
    if e.tag == 'button':
        return 'bool' if 'CHECK' in style or 'RADIO' in style else 'action'
    if e.tag == 'combo':
        return 'choice' if 'READ_ONLY' in style else 'combo'
    if e.tag == 'text':
        return 'multiline' if 'MULTI' in style else 'text'
    if e.tag == 'spinner':
        return 'number' if _get_spinner_digits(e) > 0 else 'int'
    return { 'styledText': 'multiline', 'ColorChooser': 'color', 'FontChooser': 'font' }.get(e.tag, 'text')

def _get_choices(e):
    if e.tag != 'combo':
        return None
    choices = [add.attrib[_XSWT + 'p0'] for add in e if add.tag == 'add' and _XSWT + 'p0' in add.attrib]
    content = e.attrib.get(_XSWT + 'id.content')
    if content:
        choices += [c for c in content.split(",") if c not in choices]
    return choices

def _get_spinner_digits(e):
    return int(e.attrib.get('digits', '0'))

def _get_spinner_limit(e, attr):
    """Returns the minimum or maximum of a spinner. With decimal digits, SWT stores them multiplied by 10^digits."""
    value = e.attrib.get(attr) if e.tag == 'spinner' else None
    if value is None:
        return None
    digits = _get_spinner_digits(e)
    return int(value) if digits == 0 else int(value) / 10**digits

def _find_grid_labels(root):
    """
    Returns a dictionary from control elements to the text of their label.
    Labels are found by placing the children of each composite into the cells
    of its GridLayout, as SWT does: the label of a control is the <label> to
    its left, or the one above it (if that label is not the label of the
    control on its right). Labels that are sentences (ending with a period)
    are hints, not field labels.
    """
    def int_attr(e, name, default):
        try:
            return int(e.attrib.get(name, default))
        except ValueError:
            return default

    def is_field_label(e):
        text = e.attrib.get('text', '').strip() if e is not None and e.tag == 'label' else ''
        return text != '' and not text.endswith('.')

    labels = {}
    for composite in root.iter():
        children = composite.find(_XSWT + 'children')
        if children is None:
            continue
        layout = composite.find('layout')
        is_grid = layout is not None and layout.attrib.get(_XSWT + 'class') == 'GridLayout'
        num_columns = max(1, int_attr(layout, 'numColumns', 1)) if is_grid else 1

        cells = {} # (row, column) -> element
        positions = {} # element -> (row, column, span)
        row = column = 0
        for child in children:
            layout_data = child.find('layoutData')
            span = min(num_columns, max(1, int_attr(layout_data, 'horizontalSpan', 1) if layout_data is not None else 1))
            if column + span > num_columns:
                row, column = row + 1, 0
            positions[child] = (row, column, span)
            for c in range(column, column + span):
                cells[(row, c)] = child
            column += span

        def is_control(e):
            return e is not None and _XSWT + 'id' in e.attrib

        def right_neighbor(e):
            row, column, span = positions[e]
            return cells.get((row, column + span))

        for control, (row, column, span) in positions.items():
            if not is_control(control):
                continue
            left = cells.get((row, column - 1)) if column > 0 else None
            above = cells.get((row - 1, column))
            if is_field_label(left):
                labels[control] = left.attrib['text']
            elif is_field_label(above) and not is_control(right_neighbor(above)):
                labels[control] = above.attrib['text']
    return labels

def _get_label(e, grid_labels, parent_of):
    """
    The label of a button is its own text; for other controls, see
    _find_grid_labels(). The title of the enclosing <group>, if any, is
    prepended, e.g. "Y axis: Logarithmic".
    """
    label = e.attrib.get('text') if e.tag == 'button' else grid_labels.get(e)
    if label is not None:
        label = label.strip().rstrip(':')
    ancestor = parent_of.get(e)
    while ancestor is not None and not (ancestor.tag == 'group' and ancestor.attrib.get('text')):
        ancestor = parent_of.get(ancestor)
    group = ancestor.attrib['text'].strip() if ancestor is not None else None
    if group and label and not label.lower().startswith(group.lower()):
        return f"{group}: {label}"
    return label or group
