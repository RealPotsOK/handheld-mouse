JOYSTICK HANDLE - CONTROL POINT SPREADSHEET WORKFLOW (FreeCAD 1.1.x)
========================================================================
This package supports your existing 31 editable B-spline cross-sections and
your two-piece front/rear housing with approximately 2 mm walls.

WHAT IS STORED
Sections: sketch name, exact sketch placement (xyz + quaternion), spline degree,
          periodicity, knot vector, multiplicities and number of poles.
Points:   section index, pole index, local x/y/z coordinates in mm and weight.
These are B-spline CONTROL POLES, not sampled points on the visible curve.

MOST IMPORTANT
Your newest moved/dragged control points exist ONLY in your current FreeCAD
FCStd document; this provided ORIGINAL reference workbook cannot contain edits
made on your own machine. Run the EXPORT macro on your modified document first.

A. EXPORT ACTUAL CURRENT SHAPE
1. Open and SAVE your edited Joystick_Handle_Editable.FCStd in FreeCAD.
2. Run the 01_Export_Current_Sketches.FCMacro in FreeCAD Python console:
   exec(open('/your/download/path/01_Export_Current_Sketches.FCMacro',encoding='utf-8').read())
3. The macro adds HandleSections and HandlePoints native FreeCAD Spreadsheet
   objects to that document and saves two CSV files in the directory
   Joystick_Handle_Spreadsheet_Data beside your FCStd:
      Joystick_Handle_Sections.csv
      Joystick_Handle_Points.csv
4. Save the FCStd again. The exported CSV files are compatible with Excel/Numbers.

B. EDIT INSIDE FREECAD
1. Expand your document and open HandlePoints.
2. Edit C (X) or D (Y) to change one B-spline pole. Edit E for local Z
   (generally keep local Z=0 for a planar horizontal profile).
3. Use HandleSections to edit origin_z_mm (height) if needed, while preserving
   the knot and multiplicity fields.
4. Run 02_Rebuild_From_FreeCAD_Spreadsheet.FCMacro and Save the FCStd.
5. Run your existing Joystick_Handle_Two_Piece_From_Existing.FCMacro to update
   the cavity and the front/rear screw halves after each exterior edit.

C. EDIT USING EXCEL / APPLE NUMBERS
1. Open the TWO exported CSV files in Excel or Numbers.
2. Edit numeric values in the points file; DO NOT reorder columns or change
   section/pole indices, duplicate a point, or delete any row.
3. Save BOTH files as UTF-8 CSV, retaining exactly the same filenames, in
   the same Joystick_Handle_Spreadsheet_Data folder. For import, keep your
   edited FreeCAD .FCStd active, OR start with no active document to build a
   new loft from CSV only.
4. Run 03_Rebuild_From_CSV.FCMacro.
5. Run your existing 2-piece macro to update the housing (if desired).

The .XLSX file in this package is a REFERENCE of the ORIGINAL shape only,
not your Mac's latest modified version. The runtime-exported CSV and native
FreeCAD sheet will contain your true current control points.

NOTE ON EXACTNESS
Poles plus knots/multiplicities/degree/weights capture the full geometric
B-spline definition; this is not an approximate sampled line. Edits to sketch
constraints are NOT stored. The applied profile must remain a valid closed
periodic curve and the loft must remain non-self-intersecting. The native
spreadsheet is a snapshot rather than an automatic two-way live link.

AXES
Negative X = front/trigger side; positive X = rear/palm side;
Y = lateral; Z = vertical. All dimensions mm. Original 31 profiles.

WARNING
Always save a backup of the .FCStd before applying significant edits. The
import macro validates curves before changing any sketch and uses a FreeCAD
undo transaction, but complex changes can still invalidate the loft.

VALIDATION
Macros are syntax-checked. They have NOT been executed in the actual
FreeCAD 1.1.3 runtime; API calls follow documented FreeCAD methods. If an
exception occurs, provide the traceback and we can patch it.

ONE-STEP SHELL REGENERATION
---------------------------
04_Apply_Sheet_And_Rebuild_Two_Piece.FCMacro reads edited FreeCAD
spreadsheets, rebuilds OuterLoft AND immediately regenerates both shells and
all four screw connections.
05_Apply_CSV_And_Rebuild_Two_Piece.FCMacro does the same starting from the
exported CSV data.

These call the preceding 2-piece model construction automatically. If the
loft changes substantially, the old fixed screw locations may no longer fit.
The clamshell macro will validate the result and report an error if so.

ONE-STEP SHELL REGENERATION
---------------------------
04_Apply_Sheet_And_Rebuild_Two_Piece.FCMacro reads edited FreeCAD
spreadsheets, rebuilds OuterLoft AND immediately regenerates both shells and
all four screw connections.
05_Apply_CSV_And_Rebuild_Two_Piece.FCMacro does the same starting from the
exported CSV data.

These call the preceding 2-piece model construction automatically. If the
loft changes substantially, the old fixed screw locations may no longer fit.
The clamshell macro will validate the result and report an error if so.
