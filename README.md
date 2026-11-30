# Index Grid for QGIS

A QGIS plugin that draws a rectangular index grid over the current map view, with letters along the top and numbers down the left, and makes print layouts with the grid.

## What it does

The plugin adds two buttons to the QGIS toolbar.

**Index grid** switches the grid on and off. The grid is drawn in the project CRS, so its lines are always horizontal and vertical, and it is kept up to date as you pan and zoom. Columns are lettered AA, AB, AC and so on along the top edge of the view, and rows are numbered from 10 down the left edge. Each label sits at the centre of its square. While the grid is on, the status bar shows the index of the square under the mouse, for example AD23.

The menu beside the button holds the settings.

- **Square size**: Automatic, which is the default, takes the size from the map scale so that the squares are at least 15 mm wide on paper, for example 500 m at 1:25 000 and 5 km at 1:200 000. You can also choose a size from 10 m to 100 km or type any size in metres, and that size then stays as it is while you zoom.
- **Lettering**: "Follows the view" makes the top left square of the view AA10. "Fixed to the ground" keeps an origin that is stored in the project, so a square keeps its index wherever you pan.
- **Index labels**: letters across and numbers down (AB11), numbers across and letters down (B11), or numbers on both (02-11). Letters can start at A or at AA and can leave out I and O, which are easily read as 1 and 0. The first number can be set, and the rows can be counted from the bottom instead of the top. These choices are stored in the project.
- **Label style**: Tag, Boxed, Dark or Plain, in three sizes.
- **Heavier lines**: every 2nd, 5th or 10th line can be drawn heavier.
- **Sub-squares A to D**: each square divides into four quarters, A and B on top and C and D below, which gives references such as AD23A.
- **Save squares as layer**: makes an ordinary polygon layer of the squares in view, with the index, column and row as attributes.

**Index grid print layout** builds a print layout of the current view with the grid. You choose the paper size, orientation, scale, square size and resolution. The labels are drawn outside the map frame. An optional legend, in English or Finnish, gives the scale, a scale bar, the square size, the columns and rows on the sheet and the coordinate system. Three more options add a sub-square key, snap the map frame to whole squares, and state the magnetic declination, with a small diagram of grid, true and magnetic north. The layout can be saved as a PDF file at once.

## Installation

Download the latest zip file from the [dist](dist) folder of this repository; the current one is [index_grid_1.3.1.zip](dist/index_grid_1.3.1.zip). In QGIS, open Plugins > Manage and Install Plugins > Install from ZIP, select the file and press Install Plugin.

The plugin needs QGIS 3.40 or newer and nothing else. It has been tested on QGIS 4.0.

## Good to know

The project CRS must be a projected one. A CRS in degrees, such as WGS 84 (EPSG:4326), is refused. A CRS that stretches distances, such as Web Mercator (EPSG:3857), gives a warning that states the true size of a square on the ground.

In "Follows the view" mode, AA10 is the first square that is at least half visible. A narrower strip at the left or top edge of the view has no label and no index, and the same place gets a different index when the map moves. Use "Fixed to the ground" when the indices must stay the same between views and prints. With fixed lettering, the automatic size no longer changes with the zoom but stays as it was when the origin was set.

In "Fixed to the ground" mode, columns to the left of the origin are written with a minus sign, and rows above it count down from 9.

The magnetic declination is calculated with the World Magnetic Model, WMM2025, for the middle of the sheet and the current date. The model is valid until the end of 2029 and describes the main field of the Earth. Local magnetic anomalies, which can be strong over iron-rich bedrock, are not included.

The grid is a set of temporary layers that the plugin redraws. Use "Save squares as layer" and export the result to keep the squares.

## Licence

GNU General Public License, version 2 or later. See [LICENSE](LICENSE).

## Author

Jussi Mattila, jussi@sgeo.fi
