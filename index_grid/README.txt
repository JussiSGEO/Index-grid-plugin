Index Grid, a QGIS plugin
=========================

Draws a rectangular index grid over the current map view in the project CRS.
Columns are lettered AA, AB, AC and so on along the top, rows are numbered from
10 down the left, and each label sits at the centre of its square.

Buttons
- Index grid: switches the grid on and off. The arrow beside it opens the menu
  with the square size, the lettering mode (follows the view, or fixed to the
  ground), the label style and size, heavier lines, sub-squares A to D, and the
  command "Save squares as layer".
- Index grid print layout: makes a print layout of the view with the grid, with
  a choice of paper size, scale, resolution, a legend in English or Finnish, an
  optional sub-square key and snapping of the map frame to whole squares.

While the grid is on, the status bar shows the index of the square under the
mouse. The project CRS must be a projected one; a CRS in degrees is refused,
and a CRS that stretches distances (such as Web Mercator) gives a warning.

Install: Plugins > Manage and Install Plugins > Install from ZIP.
Works in QGIS 3.40 and later, including QGIS 4.

Author: Jussi Mattila, jussi@sgeo.fi
Licence: GNU General Public License, version 2 or later (file LICENSE).
