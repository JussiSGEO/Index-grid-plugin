# Index Grid, a QGIS plugin
# Copyright (C) 2026 Jussi Mattila
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details (file LICENSE).
#
# Index Grid: draws a rectangular grid in the project CRS for the current map view,
# with letters (AA, AB, ...) along the top edge and numbers (10, 11, ...) down the left edge.
import datetime
import math
import os
import string

from qgis.PyQt.QtCore import Qt, QPointF, QRectF, QSizeF, QTimer
from qgis.PyQt.QtGui import QAction, QColor, QFont, QIcon, QPolygonF
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QInputDialog, QLabel,
    QLineEdit, QMenu, QToolButton,
)
from .wmm import WMM_NAME, WMM_VALID_UNTIL, decimal_year, declination
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsDistanceArea, QgsFeature, QgsFillSymbol, QgsGeometry, QgsLayoutExporter, QgsLayoutItemLabel,
    QgsLayoutItemMap, QgsLayoutItemMapGrid, QgsLayoutItemPage, QgsLayoutItemPicture, QgsLayoutItemPolyline,
    QgsLayoutItemScaleBar, QgsLayoutItemShape, QgsLayoutMeasurement, QgsLayoutPoint, QgsLineSymbol,
    QgsNullSymbolRenderer,
    QgsPalLayerSettings, QgsPointXY, QgsPrintLayout, QgsProject, QgsRectangle, QgsSettings,
    QgsSingleSymbolRenderer, QgsTextBackgroundSettings, QgsTextBufferSettings, QgsTextFormat, QgsUnitTypes,
    QgsVectorLayer, QgsVectorLayerSimpleLabeling,
)

# square sizes in metres
SIZES = [10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000]
AUTO_MM = 15.0               # automatic size: the smallest size whose squares are at least this wide on paper
STYLES = ["Tag", "Boxed", "Dark", "Plain"]                    # label style templates
HEAVY = {0: "Off", 2: "Every 2nd line", 5: "Every 5th line", 10: "Every 10th line"}
LABEL_SIZES = {"Small": 9, "Medium": 12, "Large": 15}         # points, on screen
MIN_PIXELS = 8               # squares smaller than this on screen are not drawn
MAX_SQUARES = 20000          # refuse to save more squares than this
GROUP_NAME = "Index grid"
NAVY = QColor(20, 40, 90)
BLACK = QColor(0, 0, 0)
WHITE = QColor(255, 255, 255)

# the words of the printed legend, in English and in Finnish
WORDS = {
    "English": {
        "scale": "Scale %s",
        "grid": "Index grid, %s squares",
        "heavy": ", heavy lines every %s",
        "range": "Columns %s to %s   |   Rows %s to %s",
        "sub": "Each square divides into four %s sub-squares A, B, C and D, as drawn in square %s on the map. "
               "Example: %s",
        "sub_plain": "Each square divides into four %s sub-squares A, B, C and D. Example: %s",
        "magnetic": "Magnetic declination %s (%s, %s %d)\nMagnetic north is %s of grid north",
        "east": "east", "west": "west", "not_to_angle": "Not to angle",
        "months": ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                   "October", "November", "December"],
    },
    "Finnish": {
        "scale": "Mittakaava %s",
        "grid": "Indeksiruudukko, ruudut %s",
        "heavy": ", vahvennettu viiva %s välein",
        "range": "Sarakkeet %s–%s   |   Rivit %s–%s",
        "sub": "Kukin ruutu voidaan jakaa neljään aliruutuun (%s) A, B, C ja D, kuten kartan ruudussa %s. "
               "Esimerkki: %s",
        "sub_plain": "Kukin ruutu voidaan jakaa neljään aliruutuun (%s) A, B, C ja D. Esimerkki: %s",
        "magnetic": "Magneettinen eranto %s (%s, %s %d)\nMagneettinen pohjoinen on %s karttapohjoisesta",
        "east": "itään", "west": "länteen", "not_to_angle": "Ei mittatarkka",
        "months": ["tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu", "heinäkuu", "elokuu",
                   "syyskuu", "lokakuu", "marraskuu", "joulukuu"],
    },
}


def size_name(metres):
    # 500 becomes "500 m" and 2000 becomes "2 km"
    if metres >= 1000 and (metres * 10) % 1000 == 0:
        return "%g km" % (metres / 1000.0)
    return "%g m" % metres


def auto_size(scale):
    # the square size that suits a map scale: 500 m at 1:25 000, 5 km at 1:200 000
    for metres in SIZES:
        if metres >= AUTO_MM / 1000.0 * scale:
            return float(metres)
    return float(SIZES[-1])


def letters(index, double, skip):
    # The letters of a column or row, counted from 0.
    # double: AA, AB ... ZZ, then AAA. Otherwise A, B ... Z, then AA, as in a spreadsheet.
    # skip leaves out I and O, which are easily read as 1 and 0.
    # Squares before the origin (fixed lettering only) get a minus sign.
    alphabet = string.ascii_uppercase
    if skip:
        alphabet = alphabet.replace("I", "").replace("O", "")
    base = len(alphabet)
    sign = ""
    if index < 0:
        sign = "-"
        index = -index - 1
    if double:
        if index < base * base:
            return sign + alphabet[index // base] + alphabet[index % base]
        index = index - base * base
        first = alphabet[(index // (base * base)) % base]
        return sign + first + alphabet[(index // base) % base] + alphabet[index % base]
    text = ""
    index = index + 1
    while index > 0:
        index, rest = divmod(index - 1, base)
        text = alphabet[rest] + text
    return sign + text


# A label scheme is a dictionary: kind is "LN" (letters across, numbers down), "NL" (numbers across,
# letters down) or "NN" (numbers on both); double and skip are for the letters; first is the first
# number; up counts the rows from the bottom.
def number_label(scheme, index):
    number = scheme["first"] + index
    return "%02d" % number if scheme["kind"] == "NN" else str(number)


def column_label(scheme, index):
    if scheme["kind"] == "LN":
        return letters(index, scheme["double"], scheme["skip"])
    return number_label(scheme, index)


def row_label(scheme, index):
    if scheme["kind"] == "NL":
        return letters(index, scheme["double"], scheme["skip"])
    return number_label(scheme, index)


def index_name(scheme, column, row):
    # the index of one square: AB11, B2 (letters first) or 02-11
    if scheme["kind"] == "NL":
        return row_label(scheme, row) + column_label(scheme, column)
    if scheme["kind"] == "NN":
        return column_label(scheme, column) + "-" + row_label(scheme, row)
    return column_label(scheme, column) + row_label(scheme, row)


# A frame says where the squares are: (x0, y0, step, up). x0 is the left edge of the first column.
# y0 is the top edge of the first row, or its bottom edge when the rows are counted from the bottom.
def row_at(frame, y):
    x0, y0, step, up = frame
    return math.floor((y - y0) / step) if up else math.floor((y0 - y) / step)


def row_middle(frame, row):
    x0, y0, step, up = frame
    return y0 + (row + 0.5) * step if up else y0 - (row + 0.5) * step


def row_top(frame, row):
    x0, y0, step, up = frame
    return y0 + (row + 1) * step if up else y0 - row * step


def rows_between(frame, y_low, y_high):
    # the row numbers that can touch the band between two y values, with one to spare at each end
    a = row_at(frame, y_low)
    b = row_at(frame, y_high)
    return range(min(a, b) - 1, max(a, b) + 2)


def nice_number(value):
    # the first of 1, 2, 2.5 or 5 times a power of ten that is not below the value
    power = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if step * power >= value:
            return step * power
    return 10 * power


def scale_text(scale):
    # 25000 becomes "1:25 000"
    return "1:" + "{:,}".format(int(round(scale))).replace(",", " ")


def colour_text(colour):
    # a QColor written the way symbol properties expect it: red,green,blue,alpha
    return "%d,%d,%d,%d" % (colour.red(), colour.green(), colour.blue(), colour.alpha())


def line_colour(style):
    # navy lines with the navy label styles, black lines with the black ones
    return NAVY if style in ("Tag", "Dark") else BLACK


def style_colours(style):
    # text colour, box fill, box outline and corner radius (mm) of a label style; Plain has no box
    if style == "Boxed":
        return BLACK, WHITE, BLACK, 0.0
    if style == "Dark":
        return WHITE, QColor(20, 40, 90, 240), QColor(20, 40, 90, 240), 1.0
    if style == "Plain":
        return BLACK, None, None, 0.0
    return NAVY, QColor(255, 255, 255, 230), QColor(20, 40, 90, 130), 1.0


def text_format(style, size):
    # the look of a label on screen in one of the four style templates
    text = QgsTextFormat()
    font = QFont()
    font.setBold(True)
    text.setFont(font)
    text.setSize(size)
    if style == "Plain":
        text.setColor(BLACK)
        buffer = QgsTextBufferSettings()
        buffer.setEnabled(True)
        buffer.setSize(1.0)
        buffer.setColor(WHITE)
        text.setBuffer(buffer)
        return text
    text_colour, fill, stroke, radius = style_colours(style)
    text.setColor(text_colour)
    background = QgsTextBackgroundSettings()
    background.setEnabled(True)
    background.setType(QgsTextBackgroundSettings.ShapeType.ShapeRectangle)
    background.setSizeType(QgsTextBackgroundSettings.SizeType.SizeBuffer)
    background.setSize(QSizeF(1.0, 0.5))
    background.setRadii(QSizeF(radius, radius))
    background.setFillSymbol(QgsFillSymbol.createSimple({
        "color": colour_text(fill), "outline_color": colour_text(stroke), "outline_width": "0.15"}))
    text.setBackground(background)
    return text


class PrintDialog(QDialog):
    # the options asked before a print layout is made
    def __init__(self, parent, default_title, size, subsquares):
        super().__init__(parent)
        self.setWindowTitle("Index grid print layout")
        form = QFormLayout(self)
        self.title = QLineEdit(default_title)
        self.title.setMinimumWidth(320)
        form.addRow("Title", self.title)
        self.paper = QComboBox()
        self.paper.addItems(["A4", "A3", "A2", "A1", "A0", "Letter", "Legal"])
        self.paper.setCurrentText("A3")
        form.addRow("Paper size", self.paper)
        self.orientation = QComboBox()
        self.orientation.addItems(["Landscape", "Portrait"])
        form.addRow("Orientation", self.orientation)
        self.scale = QComboBox()
        self.scale.setEditable(True)
        self.scale.addItems(["Fit the current view", "1:5 000", "1:10 000", "1:15 000", "1:20 000", "1:25 000",
                             "1:50 000", "1:100 000", "1:250 000"])
        form.addRow("Scale", self.scale)
        # size 0 stands for automatic, which is the first entry and is returned as None
        self.sizes = [None] + sorted(set(SIZES + ([size] if size > 0 else [])))
        self.squares = QComboBox()
        self.squares.addItems(["Automatic, from the scale"] + [size_name(value) for value in self.sizes[1:]])
        self.squares.setCurrentIndex(self.sizes.index(size) if size > 0 else 0)
        form.addRow("Grid squares", self.squares)
        self.dpi = QComboBox()
        self.dpi.setEditable(True)
        self.dpi.addItems(["150", "300", "600"])
        self.dpi.setCurrentText("300")
        form.addRow("Resolution (dpi)", self.dpi)
        self.legend = QCheckBox("Add a legend with the scale and grid details")
        self.legend.setChecked(True)
        form.addRow("", self.legend)
        self.language = QComboBox()
        self.language.addItems(["English", "Finnish"])
        form.addRow("Legend language", self.language)
        self.subsquares = QCheckBox("Add the sub-square key (A, B, C, D) to the legend")
        self.subsquares.setChecked(subsquares)
        form.addRow("", self.subsquares)
        self.snap = QCheckBox("Snap the map frame to whole squares")
        form.addRow("", self.snap)
        self.declination = QCheckBox("Add the magnetic declination to the legend")
        form.addRow("", self.declination)
        self.pdf = QCheckBox("Also save the map as a PDF file")
        form.addRow("", self.pdf)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def chosen_scale(self):
        # None means fit the current view; otherwise the number after "1:"
        digits = "".join(ch for ch in self.scale.currentText().split(":")[-1] if ch.isdigit())
        return float(digits) if digits and float(digits) > 0 else None

    def chosen_size(self):
        return self.sizes[self.squares.currentIndex()]

    def chosen_dpi(self):
        digits = "".join(ch for ch in self.dpi.currentText() if ch.isdigit())
        return min(max(int(digits), 50), 1200) if digits else 300


class IndexGridPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.active = False      # True while the grid is switched on
        self.busy = False
        self.last_key = None
        self.visible = {}        # layer kind -> ticked or not, kept across redraws
        self.frame = None        # (x0, y0, step, up) of the grid on screen, see row_at
        self.drawn_size = 500.0  # the square size of the grid on screen, in metres

    # ---------- settings ----------
    # The square size and the look are kept in the QGIS settings.
    # The lettering mode and the fixed origin belong to the project.
    def setting(self, name, default):
        return QgsSettings().value("index_grid/" + name, default, type=type(default))

    def set_setting(self, name, value):
        QgsSettings().setValue("index_grid/" + name, value)
        if self.active:
            self.refresh(quiet=False)

    def size_setting(self):
        # the size chosen in the menu, in metres; 0 stands for automatic
        return self.setting("size", 0.0)

    def size_for(self, scale, setting=None):
        # The square size to draw at a map scale. A size chosen by hand is used as it is.
        # Automatic takes the size from the scale, except with fixed lettering, where it keeps
        # the size the grid had when the origin was set, so that the indices stay the same.
        if setting is None:
            setting = self.size_setting()
        if setting > 0:
            return setting
        if self.fixed():
            stored = QgsProject.instance().readDoubleEntry("index_grid", "origin_size", 0.0)[0]
            if stored > 0:
                return stored
        return auto_size(scale)

    def fixed(self):
        return QgsProject.instance().readEntry("index_grid", "mode", "follow")[0] == "fixed"

    def scheme(self):
        # how the squares are named; kept in the project, because it decides what an index means
        project = QgsProject.instance()
        kind = project.readEntry("index_grid", "labels_kind", "LN")[0]
        return {
            "kind": kind if kind in ("LN", "NL", "NN") else "LN",
            "double": project.readBoolEntry("index_grid", "labels_double", True)[0],
            "first": project.readNumEntry("index_grid", "labels_first", 10)[0],
            "skip": project.readBoolEntry("index_grid", "labels_skip", False)[0],
            "up": project.readBoolEntry("index_grid", "labels_up", False)[0],
        }

    def set_label_option(self, name, value):
        project = QgsProject.instance()
        if isinstance(value, bool):
            project.writeEntryBool("index_grid", "labels_" + name, value)
        else:
            project.writeEntry("index_grid", "labels_" + name, value)
        if name == "up" and self.fixed():
            self.set_origin()        # the origin is a corner of the first square, which has just changed
        elif self.active:
            self.refresh(quiet=False)

    def ask_first_number(self):
        value, accepted = QInputDialog.getInt(self.iface.mainWindow(), "Index Grid", "First number",
                                              self.scheme()["first"], 0, 9999)
        if accepted:
            self.set_label_option("first", int(value))

    def fixed_origin(self):
        project = QgsProject.instance()
        x, found_x = project.readDoubleEntry("index_grid", "origin_x", 0.0)
        y, found_y = project.readDoubleEntry("index_grid", "origin_y", 0.0)
        return (x, y) if found_x and found_y else None

    # ---------- toolbar and menu ----------
    def initGui(self):
        window = self.iface.mainWindow()
        folder = os.path.dirname(__file__)
        self.action = QAction(QIcon(os.path.join(folder, "icon.svg")), "Index grid", window)
        self.action.setToolTip("Switch the index grid on or off")
        self.action.setCheckable(True)
        self.action.triggered.connect(lambda checked=False: self.toggle())

        self.menu = QMenu(window)
        self.checks = []          # (menu item, function that says whether it is ticked)

        def add_choice(menu, text, is_on, on_click):
            item = menu.addAction(text)
            item.setCheckable(True)
            item.triggered.connect(lambda checked=False: on_click())
            self.checks.append((item, is_on))

        sizes = self.menu.addMenu("Square size")
        add_choice(sizes, "Automatic", lambda: self.size_setting() == 0, lambda: self.set_setting("size", 0.0))
        sizes.addSeparator()
        for value in SIZES:
            add_choice(sizes, size_name(value), lambda v=value: self.size_setting() == v,
                       lambda v=value: self.set_setting("size", float(v)))
        add_choice(sizes, "Other...", lambda: self.size_setting() not in [0] + SIZES, self.ask_size)

        lettering = self.menu.addMenu("Lettering")
        add_choice(lettering, "Follows the view", lambda: not self.fixed(), lambda: self.set_mode("follow"))
        add_choice(lettering, "Fixed to the ground", self.fixed, lambda: self.set_mode("fixed"))
        lettering.addSeparator()
        item = lettering.addAction("Set the origin from this view")
        item.triggered.connect(lambda checked=False: self.set_origin())

        index = self.menu.addMenu("Index labels")
        for kind, text in (("LN", "Letters across, numbers down (AB11)"),
                           ("NL", "Numbers across, letters down (B11)"),
                           ("NN", "Numbers on both (02-11)")):
            add_choice(index, text, lambda k=kind: self.scheme()["kind"] == k,
                       lambda k=kind: self.set_label_option("kind", k))
        index.addSeparator()
        add_choice(index, "Letters start at AA", lambda: self.scheme()["double"],
                   lambda: self.set_label_option("double", True))
        add_choice(index, "Letters start at A", lambda: not self.scheme()["double"],
                   lambda: self.set_label_option("double", False))
        item = index.addAction("First number...")
        item.triggered.connect(lambda checked=False: self.ask_first_number())
        index.addSeparator()
        add_choice(index, "Skip the letters I and O", lambda: self.scheme()["skip"],
                   lambda: self.set_label_option("skip", not self.scheme()["skip"]))
        add_choice(index, "Count the rows from the bottom", lambda: self.scheme()["up"],
                   lambda: self.set_label_option("up", not self.scheme()["up"]))

        styles = self.menu.addMenu("Label style")
        for name in STYLES:
            add_choice(styles, name, lambda n=name: self.setting("style", "Tag") == n,
                       lambda n=name: self.set_setting("style", n))
        label_sizes = self.menu.addMenu("Label size")
        for name in LABEL_SIZES:
            add_choice(label_sizes, name, lambda n=name: self.setting("label_size", "Medium") == n,
                       lambda n=name: self.set_setting("label_size", n))
        heavy = self.menu.addMenu("Heavier lines")
        for count, name in HEAVY.items():
            add_choice(heavy, name, lambda c=count: self.setting("heavy", 0) == c,
                       lambda c=count: self.set_setting("heavy", c))
        add_choice(self.menu, "Sub-squares A to D", lambda: self.setting("subsquares", False),
                   lambda: self.set_setting("subsquares", not self.setting("subsquares", False)))
        self.menu.addSeparator()
        item = self.menu.addAction("Save squares as layer")
        item.triggered.connect(lambda checked=False: self.save_squares())
        item = self.menu.addAction("Remove the grid")
        item.triggered.connect(lambda checked=False: self.remove_grid())
        self.menu.aboutToShow.connect(self.sync_menu)

        self.button = QToolButton()
        self.button.setDefaultAction(self.action)
        self.button.setMenu(self.menu)
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.toolbar_action = self.iface.addToolBarWidget(self.button)
        self.iface.addPluginToMenu("Index Grid", self.action)

        self.print_action = QAction(QIcon(os.path.join(folder, "icon_print.svg")), "Index grid print layout", window)
        self.print_action.setToolTip("Make a print layout of this view with the index grid")
        self.print_action.triggered.connect(lambda checked=False: self.print_layout())
        self.iface.addToolBarIcon(self.print_action)
        self.iface.addPluginToMenu("Index Grid", self.print_action)

        # the index of the square under the mouse, shown in the status bar while the grid is on
        self.status = QLabel("")
        self.status.setMinimumWidth(110)
        self.status.setVisible(False)
        window.statusBar().addPermanentWidget(self.status)
        self.iface.mapCanvas().xyCoordinates.connect(self.on_mouse)

        # redraw a moment after the user stops panning or zooming
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.on_timer)
        self.iface.mapCanvas().extentsChanged.connect(self.on_extent_changed)

    def unload(self):
        canvas = self.iface.mapCanvas()
        canvas.extentsChanged.disconnect(self.on_extent_changed)
        canvas.xyCoordinates.disconnect(self.on_mouse)
        self.timer.stop()
        self.iface.mainWindow().statusBar().removeWidget(self.status)
        self.status.deleteLater()
        self.iface.removeToolBarIcon(self.toolbar_action)
        self.iface.removeToolBarIcon(self.print_action)
        self.iface.removePluginMenu("Index Grid", self.action)
        self.iface.removePluginMenu("Index Grid", self.print_action)

    def sync_menu(self):
        # tick the menu items that match the current settings
        for item, is_on in self.checks:
            item.setChecked(bool(is_on()))

    def message(self, text, level=Qgis.MessageLevel.Info):
        self.iface.messageBar().pushMessage("Index Grid", text, level=level, duration=8)

    def toggle(self):
        if self.active:
            self.remove_grid()
        else:
            self.active = True
            self.refresh(quiet=False)
        self.action.setChecked(self.active)

    def ask_size(self):
        value, accepted = QInputDialog.getDouble(self.iface.mainWindow(), "Index Grid", "Square size in metres",
                                                 self.size_for(self.iface.mapCanvas().scale()), 1, 1000000, 0)
        if accepted:
            self.set_setting("size", float(value))

    def set_mode(self, mode):
        project = QgsProject.instance()
        project.writeEntry("index_grid", "mode", mode)
        if mode == "fixed" and self.fixed_origin() is None:
            self.set_origin()
            return
        if self.active:
            self.refresh(quiet=False)

    def set_origin(self):
        # the first square of the view becomes the first index, and stays there until this is used again
        canvas = self.iface.mapCanvas()
        crs = canvas.mapSettings().destinationCrs()
        if crs.isGeographic():
            self.message("The project CRS uses degrees. Change it to a projected CRS first.",
                         Qgis.MessageLevel.Warning)
            return
        project = QgsProject.instance()
        project.removeEntry("index_grid", "origin_size")
        size = self.size_for(canvas.scale()) if self.size_setting() > 0 else auto_size(canvas.scale())
        step = self.step(crs, size)
        px = canvas.mapUnitsPerPixel()
        pad_left, pad_top = self.pads()
        scheme = self.scheme()
        x0, y0 = self.view_origin(canvas.extent(), step, pad_left * px, pad_top * px, scheme["up"], 10 * px)
        project.writeEntryDouble("index_grid", "origin_size", size)
        project.writeEntryDouble("index_grid", "origin_x", x0)
        project.writeEntryDouble("index_grid", "origin_y", y0)
        project.writeEntry("index_grid", "mode", "fixed")
        self.message("The origin is set: the %s left square of this view is %s. Save the project to keep it."
                     % ("bottom" if scheme["up"] else "top", index_name(scheme, 0, 0)))
        if self.active:
            self.refresh(quiet=True)

    # ---------- following the view ----------
    def view_key(self):
        canvas = self.iface.mapCanvas()
        return (canvas.extent().toString(3), canvas.mapSettings().destinationCrs().authid())

    def on_extent_changed(self):
        if self.active and not self.busy:
            self.timer.start()

    def on_timer(self):
        if self.active and self.view_key() != self.last_key:
            self.refresh(quiet=True)

    def on_mouse(self, point):
        if not self.active or self.frame is None:
            return
        self.status.setText(self.index_at(point.x(), point.y()))

    def index_at(self, x, y):
        # the index of the square at a map position, for example AD23, or AD23A with sub-squares
        x0, y0, step, up = self.frame
        column = math.floor((x - x0) / step)
        row = row_at(self.frame, y)
        if (column < 0 or row < 0) and not self.fixed():
            return ""
        text = "Index  " + index_name(self.scheme(), column, row)
        if self.setting("subsquares", False):
            right = (x - x0) / step - column >= 0.5
            lower = y < row_middle(self.frame, row)
            text += "CD"[right] if lower else "AB"[right]
        return text

    # ---------- geometry helpers ----------
    def step(self, crs, size):
        # the square size in the map units of the CRS (the same number for a CRS in metres)
        return size * QgsUnitTypes.fromUnitToUnitFactor(Qgis.DistanceUnit.Meters, crs.mapUnits())

    def pads(self):
        # room in pixels kept free at the left and top of the view for the row and column labels
        factor = LABEL_SIZES.get(self.setting("label_size", "Medium"), 12) / 12.0
        return 50 * factor, 32 * factor

    def view_origin(self, extent, step, pad_left, pad_top, up=False, pad_bottom=0.0):
        # The corner of the first square when the lettering follows the view: the first column and
        # the first row whose centre is inside the view, clear of the pads. The first row is the
        # top one, or the bottom one when the rows are counted from the bottom.
        column = math.ceil((extent.xMinimum() + pad_left) / step - 0.5)
        if up:
            row = math.ceil((extent.yMinimum() + pad_bottom) / step - 0.5)
        else:
            row = math.floor((extent.yMaximum() - pad_top) / step + 0.5)
        return column * step, row * step

    def ground_size(self, crs, centre, step):
        # how long one side of a square really is on the ground, in metres, at the middle of the view
        measure = QgsDistanceArea()
        measure.setSourceCrs(crs, QgsProject.instance().transformContext())
        measure.setEllipsoid("WGS84")
        length = measure.measureLine(QgsPointXY(centre.x() - step / 2, centre.y()),
                                     QgsPointXY(centre.x() + step / 2, centre.y()))
        return measure.convertLengthMeasurement(length, Qgis.DistanceUnit.Meters)

    def crs_note(self, crs, centre, step, size):
        # a warning text when the CRS stretches distances, otherwise an empty text
        try:
            true_size = self.ground_size(crs, centre, step)
        except Exception:
            return ""
        if abs(true_size - size) / size <= 0.02:
            return ""
        return ("The project CRS (%s) stretches distances. A %s square here measures about %s on the ground."
                % (crs.authid(), size_name(size), size_name(float("%.2g" % true_size))))

    # ---------- layers ----------
    def remove_layers(self):
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        for layer in list(project.mapLayers().values()):
            if layer.customProperty("index_grid") == "auto":
                # note whether the layer was ticked, so that the next redraw keeps it that way
                node = root.findLayer(layer.id())
                kind = layer.customProperty("index_kind")
                if node is not None and kind:
                    self.visible[kind] = node.itemVisibilityChecked()
                project.removeMapLayer(layer.id())

    def put_layer(self, group, kind, layer, on_top):
        # Show a freshly built grid layer. If the layer is already in the project, only its contents
        # and its look are replaced, which keeps the layer list steady and the user's ticks intact.
        project = QgsProject.instance()
        old = None
        for candidate in project.mapLayers().values():
            if candidate.customProperty("index_grid") == "auto" and candidate.customProperty("index_kind") == kind:
                old = candidate
                break
        if old is not None and old.providerType() == "memory" and old.crs() == layer.crs():
            provider = old.dataProvider()
            provider.truncate()
            provider.addFeatures(list(layer.getFeatures()))
            old.updateExtents()
            old.setRenderer(layer.renderer().clone())
            if layer.labeling() is not None:
                old.setLabeling(layer.labeling().clone())
            old.triggerRepaint()
            return
        if old is not None:
            project.removeMapLayer(old.id())
        layer.setCustomProperty("index_kind", kind)
        project.addMapLayer(layer, False)
        node = group.insertLayer(0, layer) if on_top else group.addLayer(layer)
        if node is not None and not self.visible.get(kind, True):
            node.setItemVisibilityChecked(False)

    def remove_grid(self):
        self.active = False
        self.frame = None
        self.action.setChecked(False)
        self.status.setText("")
        self.status.setVisible(False)
        self.remove_layers()
        # take the empty group away as well
        root = QgsProject.instance().layerTreeRoot()
        group = root.findGroup(GROUP_NAME)
        while group is not None and len(group.children()) == 0:
            root.removeChildNode(group)
            group = root.findGroup(GROUP_NAME)
        self.iface.mapCanvas().refresh()

    def hide_grid(self):
        # nothing can be drawn in this view, and an old grid must not stay behind
        self.frame = None
        self.status.setText("")
        self.remove_layers()
        self.iface.mapCanvas().refresh()

    # ---------- drawing the grid on screen ----------
    def refresh(self, quiet=False):
        if self.busy:
            return
        self.busy = True
        try:
            self.build(quiet)
        finally:
            self.busy = False
            self.last_key = self.view_key()

    def build(self, quiet):
        project = QgsProject.instance()
        canvas = self.iface.mapCanvas()
        crs = canvas.mapSettings().destinationCrs()
        self.status.setVisible(True)
        if crs.isGeographic():
            self.hide_grid()
            if not quiet:
                self.message("The project CRS (%s) uses degrees, so a grid in metres can't be drawn. "
                             "Change the project CRS to a projected one, such as ETRS-TM35FIN." % crs.authid(),
                             Qgis.MessageLevel.Critical)
            return
        size = self.size_for(canvas.scale())
        self.drawn_size = size
        step = self.step(crs, size)
        extent = canvas.extent()
        px = canvas.mapUnitsPerPixel()
        if px <= 0 or step / px < MIN_PIXELS:
            self.hide_grid()
            text = "%s squares are too small to draw at this zoom. Zoom in or choose a larger size." % size_name(size)
            if quiet:
                self.iface.mainWindow().statusBar().showMessage("Index Grid: " + text, 6000)
            else:
                self.message(text, Qgis.MessageLevel.Warning)
            return

        # where the squares sit: the lines are at anchor + whole steps, and (x0, y0) is a corner of the first square
        scheme = self.scheme()
        pad_left, pad_top = self.pads()
        origin = self.fixed_origin() if self.fixed() else None
        if origin is not None:
            x0, y0 = origin
            anchor_x, anchor_y = origin
        else:
            x0, y0 = self.view_origin(extent, step, pad_left * px, pad_top * px, scheme["up"], 10 * px)
            anchor_x, anchor_y = 0.0, 0.0
        self.frame = (x0, y0, step, scheme["up"])

        style = self.setting("style", "Tag")
        heavy_every = self.setting("heavy", 0)
        label_size = LABEL_SIZES.get(self.setting("label_size", "Medium"), 12)

        # grid lines, a little longer than the view so that panning does not show their ends
        thin = []
        heavy = []
        first = math.floor((extent.xMinimum() - anchor_x) / step)
        last = math.ceil((extent.xMaximum() - anchor_x) / step)
        for k in range(first, last + 1):
            x = anchor_x + k * step
            line = QgsGeometry.fromPolylineXY([QgsPointXY(x, extent.yMinimum() - step),
                                               QgsPointXY(x, extent.yMaximum() + step)])
            (heavy if heavy_every and k % heavy_every == 0 else thin).append(line)
        first = math.floor((extent.yMinimum() - anchor_y) / step)
        last = math.ceil((extent.yMaximum() - anchor_y) / step)
        for k in range(first, last + 1):
            y = anchor_y + k * step
            line = QgsGeometry.fromPolylineXY([QgsPointXY(extent.xMinimum() - step, y),
                                               QgsPointXY(extent.xMaximum() + step, y)])
            (heavy if heavy_every and k % heavy_every == 0 else thin).append(line)

        root = project.layerTreeRoot()
        # an empty group counts as false in QGIS 4, so test for None and not for truth
        group = root.findGroup(GROUP_NAME)
        if group is None:
            group = root.insertGroup(0, GROUP_NAME)
        colour = line_colour(style)
        self.put_layer(group, "lines", self.line_layer("Grid lines", crs, thin, colour, 190, "0.3"), False)
        self.put_layer(group, "heavy", self.line_layer("Heavy lines", crs, heavy, colour, 240, "0.8"), True)
        self.put_layer(group, "labels", self.label_layer(crs, extent, px, self.frame, scheme, style, label_size), True)
        canvas.refresh()
        if not quiet:
            note = self.crs_note(crs, extent.center(), step, size)
            if note:
                self.message(note, Qgis.MessageLevel.Warning)
            else:
                self.message("%s squares%s." % (size_name(size), "" if self.size_setting() > 0 else " (automatic)"))

    def line_layer(self, name, crs, lines, colour, alpha, width):
        layer = QgsVectorLayer("LineString", name, "memory")
        layer.setCrs(crs)
        layer.setCustomProperty("index_grid", "auto")
        features = []
        for line in lines:
            feature = QgsFeature()
            feature.setGeometry(line)
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        ink = QColor(colour.red(), colour.green(), colour.blue(), alpha)
        layer.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({"color": colour_text(ink),
                                                                              "width": width})))
        return layer

    def label_layer(self, crs, extent, px, frame, scheme, style, label_size):
        # one point per label: letters along the top edge and numbers down the left edge,
        # each at the centre of its square
        x0, y0, step, up = frame
        layer = QgsVectorLayer("Point?field=text:string(12)&field=edge:string(6)", "Labels", "memory")
        layer.setCrs(crs)
        layer.setCustomProperty("index_grid", "auto")
        factor = label_size / 12.0
        pad_left, pad_top = self.pads()
        follow = not self.fixed()
        features = []

        def add(text, edge, x, y):
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
            feature.setAttributes([text, edge])
            features.append(feature)

        # when the squares are narrower than a label, only every second, third... label is shown
        skip_top = max(1, math.ceil(46 * factor * px / step))
        skip_left = max(1, math.ceil(24 * factor * px / step))
        top_y = extent.yMaximum() - 15 * factor * px
        left_x = extent.xMinimum() + 24 * factor * px
        first = math.floor((extent.xMinimum() - x0) / step)
        last = math.ceil((extent.xMaximum() - x0) / step)
        for column in range(first, last + 1):
            x = x0 + (column + 0.5) * step
            if x < extent.xMinimum() + pad_left * px or x > extent.xMaximum() - 12 * px:
                continue
            if (column < 0 and follow) or column % skip_top != 0:
                continue
            add(column_label(scheme, column), "top", x, top_y)
        for row in rows_between(frame, extent.yMinimum(), extent.yMaximum()):
            y = row_middle(frame, row)
            if y > extent.yMaximum() - pad_top * px or y < extent.yMinimum() + 10 * px:
                continue
            if (row < 0 and follow) or row % skip_left != 0:
                continue
            add(row_label(scheme, row), "left", left_x, y)

        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        layer.setRenderer(QgsNullSymbolRenderer())
        settings = QgsPalLayerSettings()
        settings.fieldName = "text"
        settings.placement = Qgis.LabelPlacement.OverPoint
        settings.placementSettings().setOverlapHandling(Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
        settings.setFormat(text_format(style, label_size))
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        return layer

    # ---------- saving the squares as an ordinary layer ----------
    def save_squares(self):
        if not self.active:
            self.active = True
            self.action.setChecked(True)
            self.refresh(quiet=True)
        if self.frame is None:
            self.message("There is no grid in this view to save.", Qgis.MessageLevel.Warning)
            return
        canvas = self.iface.mapCanvas()
        crs = canvas.mapSettings().destinationCrs()
        extent = canvas.extent()
        x0, y0, step, up = self.frame
        scheme = self.scheme()
        follow = not self.fixed()
        columns = range(math.floor((extent.xMinimum() - x0) / step), math.ceil((extent.xMaximum() - x0) / step))
        rows = [row for row in rows_between(self.frame, extent.yMinimum(), extent.yMaximum())
                if row_top(self.frame, row) > extent.yMinimum() and row_top(self.frame, row) - step < extent.yMaximum()]
        if len(columns) * len(rows) > MAX_SQUARES:
            self.message("This view has about %d squares, which is too many to save. Zoom in first."
                         % (len(columns) * len(rows)), Qgis.MessageLevel.Warning)
            return
        name = "Index squares %s" % size_name(self.drawn_size)
        layer = QgsVectorLayer("Polygon?field=index:string(16)&field=column:string(8)&field=row:string(8)",
                               name, "memory")
        layer.setCrs(crs)
        features = []
        for column in columns:
            for row in rows:
                if follow and (column < 0 or row < 0):
                    continue          # a strip at the edge that is not part of the index of this view
                left = x0 + column * step
                top = row_top(self.frame, row)
                feature = QgsFeature(layer.fields())
                feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(left, top - step, left + step, top)))
                feature.setAttributes([index_name(scheme, column, row), column_label(scheme, column),
                                       row_label(scheme, row)])
                features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        ink = line_colour(self.setting("style", "Tag"))
        layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
            "color": "0,0,0,0", "outline_color": colour_text(ink), "outline_width": "0.3"})))
        settings = QgsPalLayerSettings()
        settings.fieldName = "index"
        settings.setFormat(text_format("Plain", 8))
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        QgsProject.instance().addMapLayer(layer)
        text = "Saved %d squares as the temporary layer \"%s\". Export it to keep it." % (len(features), name)
        if follow:
            text += " The lettering follows the view, so this layer keeps the indices as they are now."
        self.message(text)

    # ---------- print layout ----------
    def print_layout(self):
        project = QgsProject.instance()
        dialog = PrintDialog(self.iface.mainWindow(), project.title() or project.baseName() or "Index map",
                             self.size_setting(), self.setting("subsquares", False))
        if not dialog.exec():
            return
        pdf_path = None
        if dialog.pdf.isChecked():
            pdf_path, chosen = QFileDialog.getSaveFileName(self.iface.mainWindow(), "Save the map as PDF",
                                                           dialog.title.text() + ".pdf", "PDF (*.pdf)")
            if not pdf_path:
                return
        layout = self.build_layout(dialog.title.text(), dialog.paper.currentText(),
                                   dialog.orientation.currentText() == "Landscape", dialog.chosen_scale(),
                                   dialog.chosen_size(), dialog.chosen_dpi(), dialog.legend.isChecked(),
                                   dialog.language.currentText(), dialog.subsquares.isChecked(),
                                   dialog.snap.isChecked(), pdf_path, dialog.declination.isChecked())
        if layout is not None:
            self.iface.openLayoutDesigner(layout)

    def layout_label(self, layout, text, x, y, w, h, size, bold, colour=NAVY, align=None, text_style=None):
        label = QgsLayoutItemLabel(layout)
        label.setText(text)
        if align is not None:
            label.setHAlign(align)
            label.setVAlign(Qt.AlignmentFlag.AlignVCenter)
        if text_style is None:
            font = QFont()
            font.setBold(bold)
            text_style = QgsTextFormat()
            text_style.setFont(font)
            text_style.setSize(size)
            text_style.setColor(colour)
        label.setTextFormat(text_style)
        label.attemptSetSceneRect(QRectF(x, y, w, h))
        layout.addLayoutItem(label)
        return label

    def map_grid(self, map_item, name, crs, interval, offset_x, offset_y):
        grid = QgsLayoutItemMapGrid(name, map_item)
        map_item.grids().addGrid(grid)
        grid.setCrs(crs)
        grid.setUnits(QgsLayoutItemMapGrid.GridUnit.MapUnit)
        grid.setIntervalX(interval)
        grid.setIntervalY(interval)
        grid.setOffsetX(offset_x)
        grid.setOffsetY(offset_y)
        grid.setStyle(QgsLayoutItemMapGrid.GridStyle.Solid)
        return grid

    def build_layout(self, title, paper, landscape, scale, size, dpi, legend, language="English",
                     subsquares=False, snap=False, pdf_path=None, magnetic=False):
        # scale None fits the current view. The map is drawn in the project CRS, as on screen.
        project = QgsProject.instance()
        canvas = self.iface.mapCanvas()
        crs = canvas.mapSettings().destinationCrs()
        if crs.isGeographic():
            self.message("The project CRS (%s) uses degrees, so a grid in metres can't be drawn. "
                         "Change the project CRS to a projected one, such as ETRS-TM35FIN." % crs.authid(),
                         Qgis.MessageLevel.Critical)
            return None
        words = WORDS.get(language, WORDS["English"])
        style = self.setting("style", "Tag")
        heavy_every = self.setting("heavy", 0)
        units = self.step(crs, 1.0)     # map units in one metre
        view = canvas.extent()

        layout = QgsPrintLayout(project)
        layout.initializeDefaults()
        page = layout.pageCollection().page(0)
        orientation = QgsLayoutItemPage.Orientation.Landscape if landscape else QgsLayoutItemPage.Orientation.Portrait
        page.setPageSize(paper, orientation)
        page_w = page.pageSize().width()
        page_h = page.pageSize().height()
        layout.renderContext().setDpi(dpi)

        # millimetres: page margin, room for the labels at the left and top, and a strip for the legend
        margin = 5
        room_left, room_top = 11, 7.5
        strip = (29 if magnetic else 22) if legend else 0
        gap = 2 if legend else 0
        area_x = margin + room_left
        area_y = margin + room_top
        area_w = page_w - margin - area_x
        area_h = page_h - margin - strip - gap - area_y

        if scale is None:
            scale = nice_number(max(view.width() / units / (area_w / 1000.0),
                                    view.height() / units / (area_h / 1000.0)))
        # size None is automatic: the size comes from the scale, or from the fixed origin
        size = self.size_for(scale, size or 0.0)
        step = size * units
        on_paper = size / scale * 1000.0          # the side of one square on paper, in millimetres
        if on_paper < 4:
            self.message("%s squares are too small to print at %s. Choose larger squares or a larger scale."
                         % (size_name(size), scale_text(scale)), Qgis.MessageLevel.Warning)
            return None

        # where the lines sit: at anchor + whole steps (round coordinates, or the fixed origin)
        origin = self.fixed_origin() if self.fixed() else None
        anchor_x, anchor_y = origin if origin is not None else (0.0, 0.0)
        centre = view.center()
        map_x, map_y, map_w, map_h = area_x, area_y, area_w, area_h
        columns = math.floor(area_w / on_paper)
        rows = math.floor(area_h / on_paper)
        if snap and (columns < 1 or rows < 1):
            self.message("The squares are larger than the sheet, so the frame was not snapped.",
                         Qgis.MessageLevel.Warning)
            snap = False
        if snap:
            # the frame shrinks to whole squares and is centred in the room it had
            map_w = columns * on_paper
            map_h = rows * on_paper
            map_x = area_x + (area_w - map_w) / 2.0
            map_y = area_y + (area_h - map_h) / 2.0
            x_min = anchor_x + round((centre.x() - columns * step / 2.0 - anchor_x) / step) * step
            y_min = anchor_y + round((centre.y() - rows * step / 2.0 - anchor_y) / step) * step
            extent = QgsRectangle(x_min, y_min, x_min + columns * step, y_min + rows * step)
        else:
            half_w = map_w / 1000.0 * scale * units / 2.0
            half_h = map_h / 1000.0 * scale * units / 2.0
            extent = QgsRectangle(centre.x() - half_w, centre.y() - half_h, centre.x() + half_w, centre.y() + half_h)
        scheme = self.scheme()
        tiny = step * 1e-6
        if origin is not None:
            x0, y0 = origin
        else:
            # a tiny allowance keeps a snapped frame from losing its first square to rounding
            x0, y0 = self.view_origin(extent, step, -tiny, -tiny, scheme["up"], -tiny)
        frame = (x0, y0, step, scheme["up"])

        map_item = QgsLayoutItemMap(layout)
        map_item.attemptSetSceneRect(QRectF(map_x, map_y, map_w, map_h))
        map_item.setCrs(crs)
        # everything visible in the view, except the on-screen grid, which the layout draws itself
        map_item.setLayers([layer for layer in canvas.layers() if layer.customProperty("index_grid") != "auto"])
        map_item.setKeepLayerSet(True)
        map_item.setExtent(extent)
        map_item.setScale(scale)
        map_item.setFrameEnabled(True)
        layout.addLayoutItem(map_item)

        ink = line_colour(style)
        thin_ink = QColor(ink.red(), ink.green(), ink.blue(), 200)
        grid = self.map_grid(map_item, "Index grid", crs, step, anchor_x % step, anchor_y % step)
        grid.setLineSymbol(QgsLineSymbol.createSimple({"color": colour_text(thin_ink), "width": "0.2"}))
        if heavy_every:
            wide = step * heavy_every
            heavy = self.map_grid(map_item, "Index grid heavy lines", crs, wide, anchor_x % wide, anchor_y % wide)
            heavy.setLineSymbol(QgsLineSymbol.createSimple({"color": colour_text(ink), "width": "0.6"}))

        # The columns and rows of this sheet. A square counts only if its centre is on the sheet,
        # that is, if at least half of it is visible.
        first_column = math.ceil((extent.xMinimum() - tiny - x0) / step - 0.5)
        last_column = math.floor((extent.xMaximum() + tiny - x0) / step - 0.5)
        candidates = rows_between(frame, extent.yMinimum(), extent.yMaximum())
        sheet_rows = [row for row in candidates
                      if extent.yMinimum() - tiny <= row_middle(frame, row) <= extent.yMaximum() + tiny]
        first_row = min(sheet_rows) if sheet_rows else 0
        last_row = max(sheet_rows) if sheet_rows else -1

        # The labels are boxes outside the map frame, each level with the centre of its square
        # and a little clear of the frame. Where the squares are narrower than a box, some are left out.
        box_h = 4.4
        box_gap = 1.6
        top_w = 4.0 + 1.9 * max(len(column_label(scheme, first_column)), len(column_label(scheme, last_column)))
        left_w = 3.6 + 1.9 * max(len(row_label(scheme, first_row)), len(row_label(scheme, last_row)))
        skip_top = max(1, math.ceil((top_w + 0.8) / on_paper))
        skip_left = max(1, math.ceil((box_h + 0.8) / on_paper))
        for column in range(first_column, last_column + 1):
            if column % skip_top == 0:
                centre_x = map_x + (x0 + (column + 0.5) * step - extent.xMinimum()) / step * on_paper
                self.sheet_label(layout, column_label(scheme, column), centre_x, map_y - box_gap - box_h / 2.0,
                                 top_w, box_h, style)
        for row in sheet_rows:
            if row % skip_left == 0:
                centre_y = map_y + (extent.yMaximum() - row_middle(frame, row)) / step * on_paper
                self.sheet_label(layout, row_label(scheme, row), map_x - box_gap - left_w / 2.0, centre_y,
                                 left_w, box_h, style)

        # The sub-squares are drawn in one square near the lower left corner of the map. The square
        # must lie wholly on the sheet; if no square does, only the legend explains the sub-squares.
        example_square = ""
        drawn_on_map = False
        if subsquares and last_column >= first_column and sheet_rows:
            whole_columns = (math.ceil((extent.xMinimum() - x0) / step - 1e-6),
                             math.floor((extent.xMaximum() - x0) / step + 1e-6) - 1)
            whole_rows = [row for row in candidates
                          if row_top(frame, row) <= extent.yMaximum() + tiny
                          and row_top(frame, row) - step >= extent.yMinimum() - tiny]
            # lowest row first
            whole_rows.sort(key=lambda row: row_middle(frame, row))
            if whole_columns[1] >= whole_columns[0] and whole_rows:
                column = min(whole_columns[0] + 1, whole_columns[1])
                row = whole_rows[1] if len(whole_rows) > 1 else whole_rows[0]
                left = map_x + (x0 + column * step - extent.xMinimum()) / step * on_paper
                top = map_y + (extent.yMaximum() - row_top(frame, row)) / step * on_paper
                self.subsquare_key(layout, left, top, on_paper, False)
                drawn_on_map = True
            else:
                column, row = first_column, first_row
            example_square = index_name(scheme, column, row)

        if legend:
            def named(metres):
                # Finnish writes 2,5 km with a decimal comma
                return size_name(metres).replace(".", ",") if language == "Finnish" else size_name(metres)

            grid_text = words["grid"] % named(size)
            if heavy_every:
                grid_text += words["heavy"] % named(size * heavy_every)
            lines = [
                "%s   |   %s" % (words["scale"] % scale_text(scale), grid_text),
                words["range"] % (column_label(scheme, first_column), column_label(scheme, last_column),
                                  row_label(scheme, first_row), row_label(scheme, last_row)),
                "%s (%s)" % (crs.description(), crs.authid()),
            ]
            note = self.crs_note(crs, extent.center(), step, size)
            if note:
                lines.append(note)
            if magnetic:
                convergence, from_true = self.norths(crs, extent.center())
                lines.append(self.magnetic_note(convergence, from_true, words, language))
            strip_y = page_h - margin - strip
            self.layout_label(layout, title, area_x, strip_y, area_w * 0.42, 6, 13, True)
            self.layout_label(layout, "\n".join(lines), area_x, strip_y + 6, area_w * 0.42, strip - 6, 7.5, False)
            if example_square:
                # the key and its explanation sit side by side
                half_size = named(size / 2.0)
                if language == "Finnish":
                    half_size = "%s × %s" % (half_size, half_size)
                key_x = area_x + area_w * 0.43
                self.subsquare_key(layout, key_x, strip_y + 3, 13, True)
                if drawn_on_map:
                    sub_text = words["sub"] % (half_size, example_square, example_square + "A")
                else:
                    sub_text = words["sub_plain"] % (half_size, example_square + "A")
                self.layout_label(layout, sub_text,
                                  key_x + 15, strip_y + 2.5, area_w * 0.25 - 15, strip - 3, 7.5, False)
            segment = nice_number(0.02 * scale)      # two segments, together 40 to 50 mm long
            bar = QgsLayoutItemScaleBar(layout)
            bar.setStyle("Single Box")
            bar.setLinkedMap(map_item)
            if segment >= 1000:
                bar.setUnits(Qgis.DistanceUnit.Kilometers)
                bar.setUnitsPerSegment(segment / 1000.0)
                bar.setUnitLabel("km")
            else:
                bar.setUnits(Qgis.DistanceUnit.Meters)
                bar.setUnitsPerSegment(segment)
                bar.setUnitLabel("m")
            bar.setNumberOfSegments(2)
            bar.setNumberOfSegmentsLeft(0)
            bar.setHeight(2.2)
            bar.update()
            layout.addLayoutItem(bar)
            bar.attemptMove(QgsLayoutPoint(area_x + area_w * 0.69, strip_y + 4, Qgis.LayoutUnit.Millimeters))
            if magnetic:
                # a diagram of grid, true and magnetic north with the angles between them
                self.north_diagram(layout, area_x + area_w - 15, strip_y + strip - 6, convergence, from_true,
                                   words, language)
            else:
                # the arrow points to true north, which can differ a little from straight up
                arrow = QgsLayoutItemPicture(layout)
                arrow.setPicturePath(":/images/north_arrows/layout_default_north_arrow.svg")
                arrow.attemptSetSceneRect(QRectF(area_x + area_w - 10, strip_y + 1, 10, strip - 2))
                arrow.setLinkedMap(map_item)
                arrow.setNorthMode(QgsLayoutItemPicture.NorthMode.TrueNorth)
                layout.addLayoutItem(arrow)

        # a name that is not taken yet
        manager = project.layoutManager()
        base = "%s, %s" % (title or "Index map", scale_text(scale))
        name = base
        number = 2
        while manager.layoutByName(name) is not None:
            name = "%s (%d)" % (base, number)
            number += 1
        layout.setName(name)
        manager.addLayout(layout)
        if pdf_path:
            settings = QgsLayoutExporter.PdfExportSettings()
            settings.dpi = dpi
            result = QgsLayoutExporter(layout).exportToPdf(pdf_path, settings)
            if result == QgsLayoutExporter.ExportResult.Success:
                self.message("Saved %s" % pdf_path)
            else:
                self.message("The PDF could not be saved.", Qgis.MessageLevel.Warning)
        return layout

    def norths(self, crs, centre):
        # Two angles at the middle of the sheet, clockwise, so east is positive:
        # true north seen from grid north (straight up on the sheet), and magnetic north seen
        # from true north today, which is the magnetic declination from the World Magnetic Model.
        project = QgsProject.instance()
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        here = QgsCoordinateTransform(crs, wgs, project).transform(centre)
        up = QgsCoordinateTransform(wgs, crs, project).transform(QgsPointXY(here.x(), here.y() + 0.01))
        convergence = math.degrees(math.atan2(up.x() - centre.x(), up.y() - centre.y()))
        year = decimal_year(datetime.date.today())
        if year >= WMM_VALID_UNTIL:
            self.message("The magnetic model in this plugin has expired. Check the declination from another source.",
                         Qgis.MessageLevel.Warning)
        return convergence, declination(here.y(), here.x(), year)

    def magnetic_note(self, convergence, from_true, words, language):
        # the two legend lines about magnetic north
        today = datetime.date.today()

        def angle(value):
            text = "%.1f° %s" % (abs(value), words["east"] if value >= 0 else words["west"])
            return text.replace(".", ",") if language == "Finnish" else text

        return words["magnetic"] % (angle(from_true), WMM_NAME, words["months"][today.month - 1], today.year,
                                    angle(convergence + from_true))

    def north_diagram(self, layout, base_x, base_y, convergence, from_true, words, language):
        # Three lines from one point: grid north (GN), true north (TN) and magnetic north (MN),
        # in their true order from west to east. They are spread evenly so that all can be read,
        # and the real angle is written between each pair of neighbours.
        centre_align = Qt.AlignmentFlag.AlignHCenter
        length = 14.0
        spread = 24            # degrees between neighbouring lines as drawn
        pen = QgsLineSymbol.createSimple({"color": "0,0,0,255", "width": "0.25"})
        dashed = QgsLineSymbol.createSimple({"color": "0,0,0,255", "width": "0.15", "use_custom_dash": "1",
                                             "customdash": "0.8;0.4"})
        norths = sorted([(0.0, "GN"), (convergence, "TN"), (convergence + from_true, "MN")])
        grid_place = [name for angle, name in norths].index("GN")
        for place, (angle, name) in enumerate(norths):
            drawn = math.radians((place - grid_place) * spread)
            end_x = base_x + length * math.sin(drawn)
            end_y = base_y - length * math.cos(drawn)
            line = QgsLayoutItemPolyline(QPolygonF([QPointF(base_x, base_y), QPointF(end_x, end_y)]), layout)
            line.setSymbol(pen.clone())
            layout.addLayoutItem(line)
            shift = 3.0 * (place - grid_place)
            self.layout_label(layout, name, end_x - 4 + shift, end_y - 3.6, 8, 3.2, 6.5, True, BLACK, centre_align)
        for place in range(len(norths) - 1):
            first = (place - grid_place) * spread
            points = []
            for part in range(7):
                drawn = math.radians(first + spread * part / 6.0)
                points.append(QPointF(base_x + 9.0 * math.sin(drawn), base_y - 9.0 * math.cos(drawn)))
            arc = QgsLayoutItemPolyline(QPolygonF(points), layout)
            arc.setSymbol(dashed.clone())
            layout.addLayoutItem(arc)
            between = math.radians(first + spread / 2.0)
            value = "%.1f°" % (norths[place + 1][0] - norths[place][0])
            if language == "Finnish":
                value = value.replace(".", ",")
            self.layout_label(layout, value, base_x + 11.4 * math.sin(between) - 4,
                              base_y - 11.4 * math.cos(between) - 1.5, 8, 3, 5.5, False, BLACK, centre_align)
        self.layout_label(layout, words["not_to_angle"], base_x - 14, base_y + 1.2, 28, 3.4, 5.5, False, BLACK,
                          centre_align)

    def sheet_label(self, layout, text, centre_x, centre_y, w, h, style):
        # one label of the print: a box in the chosen style with the text in its middle
        text_colour, fill, stroke, radius = style_colours(style)
        x = centre_x - w / 2.0
        y = centre_y - h / 2.0
        if fill is not None:
            box = QgsLayoutItemShape(layout)
            box.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
            box.setCornerRadius(QgsLayoutMeasurement(radius, Qgis.LayoutUnit.Millimeters))
            box.setSymbol(QgsFillSymbol.createSimple({"color": colour_text(fill), "outline_color": colour_text(stroke),
                                                      "outline_width": "0.2"}))
            box.attemptSetSceneRect(QRectF(x, y, w, h))
            layout.addLayoutItem(box)
        label = self.layout_label(layout, text, x, y, w, h, 8, True, text_colour, Qt.AlignmentFlag.AlignHCenter)
        label.setMargin(0)

    def subsquare_key(self, layout, x, y, side, in_legend):
        # A square divided into four, lettered A B on top and C D below. In the legend it is a small
        # white box; on the map it is drawn into one square of the grid, without hiding the map.
        box = QgsLayoutItemShape(layout)
        box.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
        box.setSymbol(QgsFillSymbol.createSimple({"color": "255,255,255,255" if in_legend else "255,255,255,90",
                                                  "outline_color": "0,0,0,255",
                                                  "outline_width": "0.3" if in_legend else "0.6"}))
        box.attemptSetSceneRect(QRectF(x, y, side, side))
        layout.addLayoutItem(box)
        half = side / 2.0
        dashed = {"color": "0,0,0,255", "width": "0.25", "line_style": "dash"}
        for start, end in ((QPointF(x + half, y), QPointF(x + half, y + side)),
                           (QPointF(x, y + half), QPointF(x + side, y + half))):
            line = QgsLayoutItemPolyline(QPolygonF([start, end]), layout)
            line.setSymbol(QgsLineSymbol.createSimple(dashed))
            layout.addLayoutItem(line)
        if half < 3.5:
            return                  # the quarters are too small on paper for letters
        letter_style = text_format("Plain", min(9.0, half * 1.4))
        for letter, column, row in (("A", 0, 0), ("B", 1, 0), ("C", 0, 1), ("D", 1, 1)):
            label = self.layout_label(layout, letter, x + column * half, y + row * half, half, half, 8, True, BLACK,
                                      Qt.AlignmentFlag.AlignHCenter, letter_style)
            label.setMargin(0)
