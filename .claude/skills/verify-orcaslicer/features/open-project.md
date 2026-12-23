# Open a project

Opening a 3MF shows its parts on the plate, takes over its printer, filament and process settings, and asks the user to confirm G-code that differs from the presets.

## Sub-features

- `open-start`: a project given at the start of the program.
- `open-gcode-question`: "Modified G-code" lists the changed fields before anything can be used.
- `open-settings`: the side panel shows the values of the project, changed ones in orange.

## How to get to it (user POV)

- Double-click a `.3mf` file, or drop it on the program.
- `File > Open Project...`, Ctrl+O.
- Drop the file on an open window.
- The list of recent projects on the home page.

## Driving it with app.py

Preconditions: `launch NAME PROGRAM plain-idler.3mf` has returned.

- **Question:** `launch` lists `Modified G-code` under `dialogs`. `click NAME OK "Modified G-code"`, then `wait NAME "Slice plate" on 30`. The title becomes `plain-idler - OrcaSlicer`.
- **Settings:** `controls NAME` lists `0.28` (layer height), `* Generic PETG` and `* Bambu Lab P1S`.
- **Parts:** `shot NAME opened.png`. The part stands on the plate.

## Gotchas

- Only `open-start` is driven here. The other ways are not verified by it.
- `Loading...` stays behind the question until it is answered.
- A setting of a 3MF only counts if `different_settings_to_system` in the file names it. Otherwise the app goes back to the preset without a word, in the official release too.
