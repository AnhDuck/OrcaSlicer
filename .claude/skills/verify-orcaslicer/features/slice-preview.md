# Slice and preview

"Slice plate" computes the print, switches to Preview and shows the path in colours with time, filament and cost. After a changed setting it can be pressed again.

## Sub-features

- `slice-plate`: the button turns grey when the result is there, and "Print plate" turns green.
- `slice-figures`: the legend gives time and usage per line type and the total.
- `slice-again`: a changed setting makes "Slice plate" available again and gives a new result.
- `slice-warnings`: a notification for floating regions and ignored options.

## How to get to it (user POV)

- "Slice plate" at the top right; its arrow offers "Slice all".
- Ctrl+R.
- The Preview tab, which slices a plate without a result.

## Driving it with app.py

Preconditions: `plain-idler.3mf` is open and `Slice plate` is on.

- **Slice:** `click NAME "Slice plate"`, `wait NAME "Slice plate" off 60`, `wait NAME "Print plate" on 60`.
- **Look:** `shot NAME sliced.png`. The legend reads `Total time: 19m49s`, `Total Filament: 2.16 m 6.50g`, 136 layers, 38.00 mm.
- **Change:** `click NAME Prepare`, `enter NAME 0.28 0.24`, `wait NAME "Slice plate" on 10`.
- **Slice again:** as before. The legend has 158 layers and a longer time.
- **Compare:** `journey.py PROJECT OFFICIAL FORK --change 0.28 0.24` reports `every pixel the same` for both pictures.

## Gotchas

- Pictures taken while a notification slides in differ in the lower right corner. Repeat before reporting.
- "Slice plate" also turns grey while slicing. The result is there when the button to its right is on.
- Fuzzy skin is random. Two runs of the same program differ, so its G-code cannot be compared.
