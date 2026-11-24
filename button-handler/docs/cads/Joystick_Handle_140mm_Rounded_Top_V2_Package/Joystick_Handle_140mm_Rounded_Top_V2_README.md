# Joystick Handle — Rounded Upper Crown v2

This revision responds to the request for a more rounded, helmet-like upper head while keeping the established comfortable grip, two clean left/right shells and circular table base.

## Final geometry
- Two loft stages define the exterior: LowerLoft O00–O27 and CrownLoft O27–O30, joined into OuterLoft. The smaller crown section closes the top without an opening.
- Approximately 140.00 mm overall height and 70.01 mm maximum base width.
- Middle grip front/rear depth at sampled stations z34–91 mm: no greater than 44.61 mm.
- Curved front for index and middle fingers; no button openings.
- Nominal 2 mm XY inset shell, not constant normal thickness; solid lower base and top roof intentionally thicker.
- Left/right seam: Y=0. No screw holes, bosses or other cutouts.

## Files
- `Joystick_Handle_140mm_Rounded_Top_V2_Geometry.FCStd` — native FreeCAD document containing the finished two solids (geometry only).
- `Joystick_Handle_140mm_Rounded_Top_V2_Assembly.step` — both completed halves.
- `Joystick_Handle_140mm_Rounded_Top_V2_Left.step` / `_Right.step` — individual shells.
- `Joystick_Handle_140mm_Rounded_Top_V2_Control_Points.xlsx` — 31 control sections with 899 B-spline poles, station placements and dimensions.
- `01_Create_Rounded_Top_Spreadsheet_Master.FCMacro` — reconstructs native FreeCAD sketches, embedded spreadsheets, two native exterior lofts, a fuse, the cavity and left/right parts; saves a new editable `.FCStd` on your Mac.
- `02_Rebuild_Rounded_Top_From_Spreadsheet.FCMacro` — regenerates from changed values stored in the FreeCAD spreadsheets.

## Create the fully editable FCStd
Extract the ZIP into `~/Downloads/Joystick_Handle_140mm_Rounded_Top_V2_Package/`, open FreeCAD 1.1.3 and execute:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_140mm_Rounded_Top_V2_Package/01_Create_Rounded_Top_Spreadsheet_Master.FCMacro',encoding='utf-8').read())
```

This saves `Joystick_Handle_140mm_Rounded_Top_V2_Spreadsheet_Master.FCStd` to Downloads. It has `HandlePoints`, `HandleSections`, and `HandleSettings` as embedded tables.

To update a cell and regenerate:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_140mm_Rounded_Top_V2_Package/02_Rebuild_Rounded_Top_From_Spreadsheet.FCMacro',encoding='utf-8').read())
```

**Validation:** CAD STEP shells passed validity and single-solid topology checks using CadQuery/OCC. The `.FCStd` geometry-only ZIP structure, macro Python syntax, and 31-section / 899-pole data have been checked. FreeCAD is not installed here; the editable generator and reconstruction macro still require confirmation in FreeCAD 1.1.3.
