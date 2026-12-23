"""Projects that cover the slicer's settings, for comparing this fork's G-code with the official release's (fast.py sweep).

Every project is made from the meshes in tests/data and the settings of a base project. One series changes a single option at
a time, the other draws several at random, always the same ones for the same number.
"""
import hashlib
import json
import random
import re
import zipfile
from pathlib import Path

MESHES = Path(__file__).resolve().parents[1] / "tests" / "data"

# Names of plates: the meshes on them, each with its position, scale and the parts it is made of.
# A part is (mesh, subtype, scale, offset, paint attribute).
PLATES = {
    "cube": [[("20mm_cube", "normal_part", 1, (0, 0, 0), "")]],
    "idler": [[("extruder_idler", "normal_part", 1, (0, 0, 0), "")]],
    "stand": [[("ipadstand", "normal_part", 1, (0, 0, 0), "")]],
    "frog": [[("frog_legs", "normal_part", 1, (0, 0, 0), "")]],
    "holes": [[("cube_with_concave_hole", "normal_part", 1, (0, 0, 0), "")], [("sloping_hole", "normal_part", 1, (0, 0, 0), "")]],
    "overhangs": [[("overhang", "normal_part", 1, (0, 0, 0), "")], [("bridge", "normal_part", 1, (0, 0, 0), "")], [("V", "normal_part", 1, (0, 0, 0), "")]],
    "many": [[("20mm_cube", "normal_part", 1, (0, 0, 0), "")], [("extruder_idler", "normal_part", 1, (0, 0, 0), "")],
             [("pyramid", "normal_part", 1, (0, 0, 0), "")], [("small_dorito", "normal_part", 1, (0, 0, 0), "")]],
    "negative": [[("20mm_cube", "normal_part", 1, (0, 0, 0), ""), ("20mm_cube", "negative_part", .5, (6, 6, 8), "")]],
    "modifier": [[("20mm_cube", "normal_part", 1, (0, 0, 0), ""), ("20mm_cube", "modifier_part", .6, (5, 0, 4), "")]],
    "blocker": [[("overhang", "normal_part", 1, (0, 0, 0), ""), ("20mm_cube", "support_blocker", .5, (0, 0, 2), "")]],
    "painted": [[("20mm_cube", "normal_part", 1, (0, 0, 0), "paint_color")], [("extruder_idler", "normal_part", 1, (0, 0, 0), "paint_color")]],
    "seam-paint": [[("extruder_idler", "normal_part", 1, (0, 0, 0), "paint_seam")]],
    "support-paint": [[("overhang", "normal_part", 1, (0, 0, 0), "paint_supports")]],
    # Equal distances everywhere: the order of the walls depends on which of several closest points is taken.
    "pillars": [[("20mm_cube", "normal_part", .2, (9 * x, 9 * y, 0), "") for x in range(4) for y in range(4)]],
    "copies": [[("small_dorito", "normal_part", 1, (0, 0, 0), "")]] * 4 + [[("20mm_cube", "normal_part", .4, (0, 0, 0), "")]] * 8,
    "fuzzy-paint": [[("20mm_cube", "normal_part", 1, (0, 0, 0), "paint_fuzzy_skin")]],
}

OPTIONS = {
    "wall_generator": ["classic", "arachne"],
    "wall_loops": ["1", "2", "4"],
    "wall_sequence": ["inner wall/outer wall", "outer wall/inner wall", "inner-outer-inner wall"],
    "only_one_wall_top": ["0", "1"],
    "only_one_wall_first_layer": ["0", "1"],
    "alternate_extra_wall": ["1"],
    "precise_outer_wall": ["0", "1"],
    "detect_thin_wall": ["1"],
    "detect_overhang_wall": ["0", "1"],
    "extra_perimeters_on_overhangs": ["1"],
    "overhang_reverse": ["1"],
    "make_overhang_printable": ["1"],
    "seam_position": ["nearest", "aligned", "aligned_back", "back", "random"],
    "seam_slope_type": ["external", "all"],
    "staggered_inner_seams": ["1"],
    "role_based_wipe_speed": ["0"],
    "wipe_on_loops": ["1"],
    "layer_height": ["0.08", "0.12", "0.28"],
    "initial_layer_print_height": ["0.12", "0.28"],
    "line_width": ["0.38", "0.5"],
    "outer_wall_line_width": ["0.36", "0.5"],
    "sparse_infill_density": ["0%", "8%", "35%", "100%"],
    "sparse_infill_pattern": ["concentric", "zig-zag", "grid", "line", "cubic", "triangles", "tri-hexagon", "gyroid", "honeycomb", "adaptivecubic",
                              "alignedrectilinear", "3dhoneycomb", "hilbertcurve", "archimedeanchords", "octagramspiral", "supportcubic", "lightning",
                              "crosshatch", "crosszag", "lockedzag", "tpmsd"],
    "top_surface_pattern": ["concentric", "monotonicline", "monotonic", "rectilinear", "hilbertcurve"],
    "bottom_surface_pattern": ["concentric", "monotonic", "rectilinear"],
    "internal_solid_infill_pattern": ["concentric", "zig-zag", "monotonic"],
    "top_shell_layers": ["0", "1", "6"],
    "bottom_shell_layers": ["0", "5"],
    "infill_combination": ["1"],
    "infill_direction": ["0", "30"],
    "infill_wall_overlap": ["0%", "40%"],
    "infill_anchor": ["0", "1000"],
    "minimum_sparse_infill_area": ["0", "60"],
    "ensure_vertical_shell_thickness": ["none", "ensure_all"],
    "reduce_infill_retraction": ["0", "1"],
    "bridge_flow": ["0.8"],
    "thick_bridges": ["0", "1"],
    "ironing_type": ["top", "topmost", "solid"],
    "fuzzy_skin": ["external", "all", "allwalls"],
    "enable_support": ["1"],
    "support_type": ["normal(auto)", "tree(auto)", "tree(manual)"],
    "support_style": ["grid", "snug", "organic", "tree_slim", "tree_strong", "tree_hybrid"],
    "support_threshold_angle": ["10", "55"],
    "support_on_build_plate_only": ["1"],
    "support_interface_top_layers": ["0", "3"],
    "support_top_z_distance": ["0", "0.2"],
    "raft_layers": ["2"],
    "brim_type": ["auto_brim", "outer_only", "inner_only", "outer_and_inner", "brim_ears"],
    "brim_width": ["8"],
    "skirt_loops": ["0", "2"],
    "draft_shield": ["enabled"],
    "elefant_foot_compensation": ["0", "0.2"],
    "xy_hole_compensation": ["0.1", "-0.1"],
    "xy_contour_compensation": ["0.1", "-0.1"],
    "resolution": ["0", "0.05"],
    "enable_arc_fitting": ["0", "1"],
    "spiral_mode": ["1"],
    "print_sequence": ["by object"],
    "reduce_crossing_wall": ["1"],
    "max_travel_detour_distance": ["10"],
    "infill_first": ["1"],
    "is_infill_first": ["1"],
    "enable_prime_tower": ["0", "1"],
    "flush_into_infill": ["1"],
    "slicing_mode": ["even_odd", "close_holes"],
    "slice_closing_radius": ["0", "0.1"],
    "gap_infill_speed": ["0"],
    "filter_out_gap_fill": ["2"],
    "outer_wall_speed": ["30"],
    "slowdown_for_curled_perimeters": ["1"],
    "enable_overhang_speed": ["0", "1"],
    "exclude_object": ["1"],
    "gcode_comments": ["1"],
    "gcode_add_line_number": ["1"],
    "use_relative_e_distances": ["0"],
    "gcode_flavor": ["marlin2", "klipper", "reprapfirmware", "marlin"],
    "max_volumetric_extrusion_rate_slope": ["150"],
    "z_hop": ["0", "0.6"],
    "z_hop_types": ["Normal Lift", "Slope Lift", "Spiral Lift", "Auto Lift"],
    "retraction_length": ["0", "1.5"],
    "wipe": ["0", "1"],
    "retract_when_changing_layer": ["0", "1"],
    "fan_speedup_time": ["2"],
    "fan_kickstart": ["0.5"],
    "slow_down_for_layer_cooling": ["0"],
    "enable_pressure_advance": ["1"],
    "adaptive_pressure_advance": ["1"],
    "hole_to_polyhole": ["1"],
    "interface_shells": ["1"],
    "mmu_segmented_region_max_width": ["1"],
    "interlocking_beam": ["1"],
    "nozzle_diameter": ["0.6"],
}

RANDOM_PROJECTS = 200


def _mesh(name, scale, paint):
    vertices, triangles = [], []
    for line in (MESHES / f"{name}.obj").read_text().splitlines():
        words = line.split()
        if words[:1] == ["v"]:
            vertices.append([float(x) * scale for x in words[1:4]])
        elif words[:1] == ["f"]:
            corners = [int(re.match(r"-?\d+", w)[0]) for w in words[1:]]
            corners = [c - 1 if c > 0 else len(vertices) + c for c in corners]
            triangles += [(corners[0], corners[i], corners[i + 1]) for i in range(1, len(corners) - 1)]
    low = [min(v[a] for v in vertices) for a in range(3)]
    high = [max(v[a] for v in vertices) for a in range(3)]
    shift = [-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2]]
    rows = "".join('<vertex x="%.6f" y="%.6f" z="%.6f"/>\n' % tuple(v[a] + shift[a] for a in range(3)) for v in vertices)
    # Every third triangle is painted.
    faces = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"' + (f' {paint}="{"8" if i % 2 else "4"}"' if paint and i % 3 == 0 else "") + "/>\n"
                    for i, (a, b, c) in enumerate(triangles))
    return f"<mesh><vertices>\n{rows}</vertices><triangles>\n{faces}</triangles></mesh>", high[0] - low[0], high[1] - low[1]


def _write(path, plate, settings):
    objects, items, config, instances = [], [], [], []
    next_id = 1
    x = y = 40.0
    row = 0.0
    for index, parts in enumerate(PLATES[plate]):
        components, part_config = [], []
        width = depth = 0.0
        for mesh, subtype, scale, offset, paint in parts:
            xml, w, d = _mesh(mesh, scale, paint)
            width, depth = max(width, w), max(depth, d)
            objects.append(f'<object id="{next_id}" type="model">{xml}</object>')
            components.append(f'<component objectid="{next_id}" transform="1 0 0 0 1 0 0 0 1 {offset[0]} {offset[1]} {offset[2]}"/>')
            extra = '<metadata key="sparse_infill_density" value="70%"/><metadata key="wall_loops" value="3"/>' if subtype == "modifier_part" else ""
            part_config.append(f'<part id="{next_id}" subtype="{subtype}"><metadata key="name" value="{mesh}"/>{extra}</part>')
            next_id += 1
        if x + width > 230:
            x, y, row = 40.0, y + row + 12, 0.0
        objects.append(f'<object id="{next_id}" type="model"><components>{"".join(components)}</components></object>')
        items.append(f'<item objectid="{next_id}" transform="1 0 0 0 1 0 0 0 1 {x + width / 2:.3f} {y + depth / 2:.3f} 0" printable="1"/>')
        config.append(f'<object id="{next_id}"><metadata key="name" value="{plate}-{index}"/><metadata key="extruder" value="{1 + index % 2}"/>{"".join(part_config)}</object>')
        instances.append(f'<model_instance><metadata key="object_id" value="{next_id}"/><metadata key="instance_id" value="0"/>'
                         f'<metadata key="identify_id" value="{100 + index}"/></model_instance>')
        next_id += 1
        x += width + 12
        row = max(row, depth)
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        "3D/3dmodel.model": '<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" '
                            'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">'
                            '<metadata name="Application">BambuStudio-2.3.2</metadata><metadata name="BambuStudio:3mfVersion">1</metadata>'
                            f'<resources>{"".join(objects)}</resources><build>{"".join(items)}</build></model>',
        "Metadata/model_settings.config": f'<?xml version="1.0" encoding="UTF-8"?><config>{"".join(config)}<plate><metadata key="plater_id" value="1"/>'
                                          f'<metadata key="plater_name" value=""/><metadata key="locked" value="false"/>{"".join(instances)}</plate></config>',
        "Metadata/project_settings.config": json.dumps(settings),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, contents in files.items():
            # A fixed date, so that the same project is the same file.
            archive.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), contents)


def _changed(base, changes):
    settings = dict(base)
    for key, value in changes.items():
        settings[key] = [value] * len(base[key]) if isinstance(base.get(key), list) else value
    # The app puts every setting back to its preset that is not in this list: one entry for the process, each filament and the printer.
    settings["different_settings_to_system"] = [";".join(sorted({*filter(None, entry.split(";")), *changes}))
                                                for entry in base["different_settings_to_system"]]
    return settings


def projects(base_project, folder):
    """Writes the projects, and yields the name, changes and path of each."""
    with zipfile.ZipFile(base_project) as archive:
        base = json.loads(archive.read("Metadata/project_settings.config"))
    folder.mkdir(parents=True, exist_ok=True)
    plates = list(PLATES)
    repeatable = [p for p in plates if p != "fuzzy-paint"]  # Fuzzy skin is random, so nothing else can be compared on it.
    todo = [(f"plain-{plate}", plate, {}) for plate in plates]
    for i, (key, values) in enumerate(OPTIONS.items()):
        for value in values:
            changes = {key: value}
            if key.startswith("support_"):
                changes = {"enable_support": "1", "support_type": "normal(auto)", key: value}
            # Overhangs have something to support. The others take turns.
            plate = "overhangs" if key.startswith(("support_", "enable_support", "raft")) else repeatable[i % len(repeatable)]
            todo.append((re.sub(r"[^\w.-]+", "_", f"{key}={value}"), plate, changes))
    for number in range(RANDOM_PROJECTS):
        draw = random.Random(number)
        keys = draw.sample(list(OPTIONS), draw.randint(4, 14))
        todo.append((f"random-{number:03}", draw.choice(repeatable), {key: draw.choice(OPTIONS[key]) for key in keys if key != "fuzzy_skin"}))
    for name, plate, changes in todo:
        path = folder / f"{name}.3mf"
        _write(path, plate, _changed(base, changes))
        yield name, {"plate": plate, **changes}, path


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:20]
