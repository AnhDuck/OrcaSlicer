# Export G-code

The sliced plate is written as a G-code file to a place the user picks. This is what gets printed, so it must equal that of the official release byte by byte, apart from the time stamp and the object numbers.

## Sub-features

- `export-choose`: the arrow at the print button changes it to "Export G-code file".
- `export-dialog`: a file dialog with a proposed name made of project, filament and time.
- `export-warning`: a "warnings" question after the export if slicing gave any.
- `export-same`: same contents as from the official release.

## How to get to it (user POV)

- The arrow left of "Print plate", "Export G-code file", then the button itself.
- `File > Export > Export G-code...`.

## Driving it with app.py

Preconditions: the plate is sliced and `Print plate` is on.

- **Choose:** `click NAME "<Print plate"`, `click NAME "Export G-code file" panel`. The main button now reads `Export G-code file`.
- **Export:** `click NAME "Export G-code file" plain-idler`, `save NAME PATH.gcode`. It prints the path and a size above 1 MB.
- **Warning:** `click NAME OK warnings`.
- **Compare:** `journey.py PROJECT OFFICIAL FORK` prints `same` for each G-code file.

## Gotchas

- The File menu is drawn by the app and not driven here.
- The proposed folder is the one used last. Give `save` a full path.
- Without the click on the warning, the next click on the main window waits in vain.
