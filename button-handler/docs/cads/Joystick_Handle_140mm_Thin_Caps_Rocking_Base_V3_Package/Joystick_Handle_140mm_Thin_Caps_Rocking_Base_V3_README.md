# Ergonomic controller V3 — thinner top and bottom, gently rocking base

## Changes from V2
- Retains the 140 mm overall height, nominal 70 mm circular base, maximum 45 mm middle front-to-back grip depth, left/right split, and no openings.
- Reduces **visible lower pad height** from about 8 mm to approximately 5.4 mm.
- Makes the bottom **shallow convex / oval in the side profile**, not a flat table-foot. The 200 mm spherical-radius underside can rock gently on a surface. Its center is tangent to the table at z=0.
- Recontours the broad upper cap by trimming with a 115 mm radius spherical envelope (top height ≈140 mm). The rounded top is smoother and slightly lower/slimmer toward the perimeter.
- Nominal 2 mm XY side-wall inset; upper and bottom closed-caps remain locally thicker than the side walls.
- Two valid individual solids, left & right, no buttons/screws/holes.

**Caution:** The convex bottom does not guarantee a self-righting or stable resting position. Rocking dynamics depend on center of gravity and mass distribution. A printed prototype and ballast test are recommended before using it as a table rocker.

## Main files
- `Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Geometry.FCStd` — easy-open FreeCAD two-shell BRep geometry, with no editable sketch history.
- `Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Assembly.step` — both parts assembled in position.
- `Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Left.step` / `_Right.step` — individual shells.
- `Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Control_Points.xlsx` — editable 899 control points and 31 section records, with design settings.
- `01_Create_Thin_Caps_Rocking_Base_Spreadsheet_Master.FCMacro` — create FreeCAD native editable spreadsheet-master FCStd on your Mac.
- `02_Rebuild_Rocking_Base_From_Spreadsheet.FCMacro` — after modifying spreadsheet cells, updates all sketches and the two shells.

## How to create editable FCStd in FreeCAD 1.1.3
Extract the ZIP into Downloads, then run in FreeCAD's Python console:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Package/01_Create_Thin_Caps_Rocking_Base_Spreadsheet_Master.FCMacro', encoding='utf-8').read())
```

It saves the new document to Downloads as `Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Spreadsheet_Master.FCStd` (or an auto-numbered name). The document contains embedded `HandlePoints`, `HandleSections`, `HandleSettings`, 31 outer sketches, the two lofts, upper/lower dome-clip feature objects, an internal cavity, and left/right shell features.

To edit shape, change `HandlePoints` and/or `HandleSections` within FreeCAD and execute:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_140mm_Thin_Caps_Rocking_Base_V3_Package/02_Rebuild_Rocking_Base_From_Spreadsheet.FCMacro', encoding='utf-8').read())
```

**Validation:** Exported STEP/BREP solids passed CadQuery/OCC geometry checks. Native FCStd ZIP/XML integrity checked. Generator and rebuild macro Python syntax checked, **not** executed in FreeCAD (unavailable here). They create the FreeCAD editable dependency tree, but may need adjustments if FreeCAD 1.1.3 computes Boolean intersections differently.
