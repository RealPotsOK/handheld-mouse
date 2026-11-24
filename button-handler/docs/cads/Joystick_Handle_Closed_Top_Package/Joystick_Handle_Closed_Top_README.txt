JOYSTICK HANDLE — CLOSED TOP, SPREADSHEET MASTER
Target: FreeCAD 1.1.3 (macOS)

WHY THE TOP WAS OPEN
The previous interior cavity went to z=180 mm. In the reference CAD
geometry, that interior core protruded through the curved upper shell
(about 169 mm^3 outside the exterior), creating an unwanted opening.
The revised cavity ends at z=176 mm or lower as required by containment.
The outer surface is unchanged; the tip is now filled with material.

HOW TO FIX YOUR CURRENT SPREADSHEET-DRIVEN FCStd (recommended)
1) Open your existing Joystick_Handle_Spreadsheet_Master.FCStd.
2) Save it so the edits and spreadsheet coordinates are stored.
3) Run in FreeCAD's Python Console (change path if needed):

exec(open('/Users/jerryca/Downloads/Joystick_Handle_Closed_Top_Package/02_Rebuild_Closed_Top_From_Spreadsheet.FCMacro', encoding='utf-8').read())

This macro reads the EXISTING embedded spreadsheets (HandlePoints,
HandleSections, HandleSettings), rebuilds the 31 outer B-splines and
inner cavity, automatically protects the top, keeps FrontShell and
RearShell, and saves the document. For a saved document, it also creates
one backup file ending in _Before_Closed_Top.FCStd.

HOW TO START A NEW SPREADSHEET-DRIVEN FCStd
Open your current document (with your edited sketches or spreadsheets),
then run:

exec(open('/Users/jerryca/Downloads/Joystick_Handle_Closed_Top_Package/01_Create_Spreadsheet_Master_Closed_Top.FCMacro', encoding='utf-8').read())

A NEW FreeCAD document is saved to Downloads. The macro seeds the
spreadsheets using your current document and creates:
 - HandlePoints, HandleSections, HandleSettings
 - 31 outer sketches, up to 25 inner sketches (or fewer if needed)
 - OuterLoft, InnerLoft, HollowMaster
 - FrontShell and RearShell, with no fastener features or other holes

AFTER EDITING SPREADSHEET POINTS
Run 02_Rebuild_Closed_Top_From_Spreadsheet.FCMacro again.
The spreadsheets remain the source data; there is no live per-cell
recompute of all B-spline poles.

TOP CLOSURE / WALL THICKNESS
- The outer loft profile and front/rear split are NOT changed.
- Nominal XY wall inset remains 2 mm; not a precise surface-normal shell.
- Top cavity height setting HandleSettings!B5 is capped at 176 mm,
  or lowered automatically if your edited profile requires more clearance.
- The reference profile exterior extends to about z=185.7 mm, giving
  approximately 9.7 mm of solid material at the highest tip vertically.
- The macro explicitly checks that the interior does not protrude
  beyond the exterior, even when all CAD solids otherwise appear valid.
- Bottom is also sealed in each assembled shell; the mating faces remain
  open for assembly, as intended with two pieces.

OTHER FILES
Joystick_Handle_Closed_Top_Two_Shells.step:
 - reference-shape assembly only; does not contain your personal edits.
Joystick_Handle_Closed_Top_Geometry.FCStd:
 - geometry-only FCStd; does not contain the editable sketch history.
 - Built from STEP-quality BREP surfaces; native FreeCAD opening has not
   been runtime-verified in this environment.

VALIDATION
- Reference cavity-through-outer volume is zero in CAD boolean checks.
- Both front and rear reference shapes are valid single CAD solids.
- Updated FreeCAD macros were syntax-checked, but must be run in FreeCAD.
