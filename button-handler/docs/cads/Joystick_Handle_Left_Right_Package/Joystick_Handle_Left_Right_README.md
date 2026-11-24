# Joystick handle — left/right shells and red-guided front profile

Target: FreeCAD 1.1.3 (macOS). Units: millimetres.

## What changed

- **Split orientation:** left and right halves at **Y=0**, instead of the earlier front/rear halves at X=0. The seam runs along the forward and rear silhouette.
- **Front contour:** front-edge B-spline control poles adjusted to approximate the red curve in the user-supplied screenshot. The upper beak point is kept, with a sharper undercut immediately below it.
- **Body:** two shell solids, smooth exterior, closed upper tip, no screw bosses, no screw access holes, no button holes. Bottom of the assembled shape stays closed.
- **Wall:** nominal 2 mm XY cross-section inset. This is **not a guaranteed 2 mm surface-normal offset**; at corners, the head and roof the wall can be thicker.
- **Spreadsheet master:** the native, editable FreeCAD document is generated from the embedded `HandlePoints` and `HandleSections` sheets, with `HandleSettings` for split position and cavity limits. The point spreadsheet contains B-spline POLES, not curve-sampled coordinates.

## Recommended: create a new fully editable FCStd from your current document

1. Extract the package folder into `~/Downloads/Joystick_Handle_Left_Right_Package`.
2. In FreeCAD, open your current spreadsheet-driven `.FCStd` file.
3. Save your current document first. The creation macro does not modify it.
4. Run in the **FreeCAD Python Console**:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_Left_Right_Package/01_Create_Left_Right_Spreadsheet_Master.FCMacro', encoding='utf-8').read())
```

This creates a **new** `.FCStd` in `~/Downloads`, named:

`Joystick_Handle_Left_Right_Spreadsheet_Master.FCStd` (or a numbered suffix if that file already exists).

The script prefers the **embedded spreadsheet coordinates** in your currently open document. If none are available, it reads the existing 31 Sketcher curves. If there is no suitable source document, it uses the included original reference point data. It applies the front contour once, retaining your other edits. In the new document it stores `Front_Profile_Preset=red_front_v1` to prevent double application when generating another copy.

## Modify the handle using spreadsheet points

In the newly generated `.FCStd`, change `HandlePoints` (X and Y coordinates) or `HandleSections` (height/placement/curve definitions). **Run a rebuild** to apply the changes:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_Left_Right_Package/02_Rebuild_Left_Right_From_Spreadsheet.FCMacro', encoding='utf-8').read())
```

FreeCAD updates `OuterLoft`, `InnerLoft`, `HollowMaster`, `LeftShell`, and `RightShell`. The roof is automatically guarded against internal cavity breakout. Your spreadsheet values are the source data; updates are not live per-cell constraints, so the rebuild macro is required.

### If you drag control poles in Sketcher instead

Drag/edit an outer sketch, close Sketcher, then copy the actual B-spline poles back into the embedded spreadsheets:

```python
exec(open('/Users/jerryca/Downloads/Joystick_Handle_Left_Right_Package/03_Copy_Dragged_Sketches_To_Spreadsheet.FCMacro', encoding='utf-8').read())
```

Then run the `02_Rebuild_Left_Right_From_Spreadsheet.FCMacro` command above. **Do not run 03 if the spreadsheet has changes that are newer than the sketches**, because 03 intentionally overwrites the point cells from Sketcher geometry.

## Quick reference files

- `Joystick_Handle_Left_Right_Geometry.FCStd` — ready-to-open FreeCAD file containing only the two solid objects; **not** a native-sketch-history model.
- `Joystick_Handle_Left_Right_Red_Profile_Assembly.step` — both shells assembled.
- `Joystick_Handle_Left_Shell.step` and `Joystick_Handle_Right_Shell.step` — each half individually.
- `Joystick_Handle_Left_Right_Control_Points.xlsx` — a human-editable Excel mirror of all original reference control points **after** applying the red-front contour. Has `HandlePoints`, `HandleSections`, `HandleSettings`, and `FrontProfileGuide`. This Excel file is **not live linked** to FreeCAD. The generator copies point data from your open FreeCAD document and creates embedded FreeCAD sheets.
- `Joystick_Handle_Left_Right_Preview.png` — assembled and exploded views.

## Validation and limitations

The reference outer body, contained cavity, and two resulting shell solids have been built with OpenCascade and checked as valid, with no upper cavity overflow. The left/right split has a mathematically planar Y=0 seam. OpenCascade's analytic B-spline solid volume calculation is numerically sensitive after the split, so a strict additive volume test is not used; the split BREP topology and solid validity were checked. These STEP files are based on the reference profiles, **not** any custom points currently stored on your Mac.

The FreeCAD macros have been syntax-checked but **not run inside FreeCAD 1.1.3** in this environment. Run macro 01 on your Mac to create the fully editable FCStd from your actual spreadsheet coordinates.

The red contour is an approximate 3D interpretation of a 2D sketch. Further ergonomics adjustments should be made in the point spreadsheet and verified with a printed prototype.
