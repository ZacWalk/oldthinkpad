# Maintaining the 3D models

Each [family specification](../web/data/models/) names the pictured configuration first. Variants share geometry; they are not independently measured cases. Keep the distinction between exterior measurements, service-manual callouts and estimates in the spec. An exploded diagram establishes which assembly carries a feature, not necessarily its exact dimensions.

`legends` maps each view to the section of its location drawing on the generated machine page. A feature's `placement` records whether its position came from callout markers (`diagram`), an HMM drawing, a photograph, a replica or an estimate. The [model tests](../web/tests/test_models.py) check every callout against that drawing's numbered key and that placements read from a side or rear elevation keep the drawing's left-to-right order.

On a vertical face, `u` goes from left to right **as seen from outside that face** and `v` from bottom to top. On the top and bottom, `u` goes from machine-left to machine-right and `v` from rear to front. Attach moving features to the corresponding keyboard, lid or removable part, not to the stationary chassis.

Choose a family from the thumbnail rail, then a variant button in the bottom bar. **Normal** shows the assembled machine with a lid-angle slider on hinged models. **Exploded** replaces that slider with **Explode**, opening fully separated; at zero the parts are seated. Returning to Normal restores the lid angle. Drag to orbit, scroll or pinch to zoom, or focus the scene and use the arrow and +/- keys. Hover or tap a part for its name and parts-list number. The page icon opens the machine page, at the selected part's section when it has one. Full screen includes the scene and controls. On machine pages the model's controls are icons in its bottom-right corner, including one that explodes it; there are no tooltips.

The exploded view follows the machine page's parts-list drawing. The display shuts, the case opens into the upper case and the bottom cover, and each tier of parts separates to clear its neighbour in the drawing's top-to-bottom order. A part the drawing shows fitted from underneath drops below the bottom cover. Where no internal layout is documented, only the case, keyboard and display separate, or the two housings and display on a slate. A catalog number identifies an item in the parts list, not a disassembly step.

Each `interiors` entry names a drawing (one of the generated SVGs under `web/static/images/parts/`, named after its PDF and page) and its section, its applicable configurations and (for a catalog-only layout) its parts. `assemblies` gives the parts-list number and name of the display (`lcd-assembly`), keyboard, case (`base-cover`), bottom cover and any deck panel; `tiers` lists part ids top first, as the drawing stacks them. The [model tests](../web/tests/test_models.py) check every number against the parts-list row beside the drawing and, where the drawing prints its numbers as text, the tiers against their order. Read placement from the base openings, hinge and port faces, not from the displaced position of an item on the exploded page. `at` is the assembled centre in millimetres (right, up, front); `size` is width, height, depth. Board `outline` points run from 0 to 1 across that footprint, rear-left to front-right. Positions, thicknesses and finishes are illustrative unless separately measured. Keep layouts off sibling variants without matching evidence: the N51 drawing, for example, does not establish an N33 interior. Use photographs for color, never the dark background of the SVGs.

A display hinged on plain knuckles ends in a half-round about the hinge axis, so it rolls on the deck. With `panelInset` the panel stands clear of the deck and arms continuous with its sides carry it down at the knuckles, as on the 750 and 500; otherwise the whole lower edge is rounded, with a seam at each hinge cover. The default hinge offset keeps that end over the base when shut.

The P70 and the docks are `unit` specs: blocks rather than a base and lid. A block's `box` is width, height, depth with `at` the centre of its underside; `corners` rounds chosen plan corners, a `profile` of [z, y] points sweeps a side elevation across its width, and a `keyboard` block carries a key field (the P70's uses the `full` tooling). Features name their `block`. An interior's `axis` is the direction its drawing shows as up and `anchor` the block that holds still: the P70 is drawn face down, so its covers separate front to back, and Dock I is drawn upside down.

The [701C spec](../web/data/models/2630.json) describes the split keyboard in key-pitch units. Both plates move outward, then the right plate moves toward the typist; closing the lid reverses the path. [IBM's TrackWrite patent, figures 2–3](https://patents.google.com/patent/US5543787A/en) documents that sequence. Travel and cam timing are approximations. The home page and service pages use the same interactive rig with a still poster when WebGL or JavaScript is unavailable.

## Check and render

From the repository root, using the site's `.venv` (see [Run locally](../README.md#run-locally)):

```powershell
.\.venv\Scripts\python.exe -m tools.render_models --check
.\.venv\Scripts\python.exe -m tools.render_models 2630
.\.venv\Scripts\python.exe -m tools.render_models --brand
```

`--check` exercises configurations and geometry without writing posters. Passing a machine type refreshes its two WebP posters; omit the type for all machines. The machine pages embed the poster through `_parts_model.html` when [the generator](service-references.md) runs, so regenerate them if the pictured configuration's label changes. `--brand` is separate: it renders the 701C master, transparent home images and social preview. After changing the brand art, use the portfolio's `tools\sync_site_cards.ps1` to refresh the other sites' local copies.
