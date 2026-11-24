# Exercise Gaming Handle V4 — 4 Round, Nut-Mounted Pushbuttons

**Change from V3:** The three finger controls are now purchased **ROUND threaded pushbuttons** with retaining nuts, **not** square 11 mm printable paddles. The fourth, top thumb button uses the same mounting style.

## Supplied switch drawing / geometry

| Parameter | Value in V4 | Source / qualification |
|---|---:|---|
| Switch nominal mounting diameter | Ø12.0 mm | User image |
| Printable through-hole | Ø12.3 mm | +0.3 mm trial tolerance, tune to printer |
| Visible button head outside diameter | Ø17.3 mm | User image |
| Switch total length | 21 mm | User image |
| Above-panel height | ≈7.3 mm | Drawing interpretation; confirm with real part |
| Retaining nut outside diameter | **Ø18 mm REFERENCE** | NOT specified by drawing: measure before final assembly |
| Switch outer seating thickness at finger mounts | **3.0 mm** | CAD design |
| Center-to-center pitch of three round finger switches | 24 mm | CAD design |

Each finger button mounts through a flat circular support plate integrated with the curved front half. The nut tightens against a flat face on the INSIDE. The nut and threaded body in the CAD assembly are **reference geometry**, not 3D printed parts. Install the threaded switches and tighten their nuts before closing the shell.

The main grip contour retains approximately 139 mm height and 40.2 mm maximum width. The little finger can rest on the lower grip below the third finger switch.

## Internal electronics

The CAD assembly includes provisional placement blocks (not exact real device models):
- LiPo 1S: 22 × 7 × 40 mm
- ESP-01S + connection space: 24 × 7 × 20 mm
- PCF8574 small carrier: 22 × 8 × 12 mm
- 3.3 V buck-boost regulator: 13 × 7 × 8 mm

**Critical:** These are only CAD space envelopes. Check real battery protection, wire routing, switch contact terminal protrusion, regulator and PCF8574 breakout size before committing to enclosure mounting posts or a charging port.

Do not power the ESP-01S directly from a 1S LiPo (up to 4.2 V fully charged). Use a correctly rated, regulated 3.3 V supply. Chargers such as TP4056 do not by themselves create regulated 3.3 V.

## Files

- `Exercise_Handle_Controller_V4_Assembly.step`: FreeCAD-compatible assembly, including colored switch and nut reference geometry and electronic placeholder solids.
- `step/01_front_shell_three_round_button_mounts.step`, `step/02_rear_palm_shell.step`: separate 3D printable B-Rep parts in assembled orientation.
- `stl/`: the two 3D printable shells, print-oriented and watertight.
- `Open_V4_in_FreeCAD.FCMacro`: FreeCAD importer that saves a native `.FCStd` document locally; requires FreeCAD to execute.
- `generate_handle_v4.py`: **editable dimensional CadQuery source**.  Edit parameter constants near file beginning to resize holes, pitch, seat thickness, etc.
- `Round_Switch_Test_Coupon.step`, `Round_Switch_Test_Coupon.stl`: optional print with Ø12.1/12.3/12.5 holes for printer calibration.
- `Exercise_Handle_V4_Round_Buttons_Preview.png`: visual overview.

## Open in FreeCAD

1. Open the assembly STEP directly in FreeCAD, or run the supplied `.FCMacro` next to the assembly STEP to save `Exercise_Handle_Controller_V4.FCStd`.
2. Only the two shell objects are **PRINT** parts. All button bodies, nuts, battery and electronics are references.
3. To change major profile dimensions, edit and run the included CadQuery source, then reimport the STEP. The STEP imports as editable solids, but not as a native FreeCAD sketch-based PartDesign feature history.

## Before installing hardware

1. Print the hole-fit coupon and insert a switch through each trial hole. The desired fit allows insertion but prevents excess looseness; add a washer if needed.
2. Measure the actual hex nut *across corners* and thread depth. The **nut dimensions were not provided**, so the assembly depicts a nominal Ø18 mm ring only.
3. Print the front half; install all three side switches with internal nuts before adding the ESP-01S, PCF8574, LiPo and regulator.
4. Check nuts can be tightened without colliding with the shell bosses or neighboring switch contacts; measure solder lug reach and wire bend radius.
5. Confirm the thumb-switch nut can be installed through the open clamshell.
6. Add insulating mounts, strain relief and secure battery retention. Never allow bare switch contacts or mounting nuts to touch a lithium pouch cell.
7. Inspect printed layers around the three side mounting rings for adequate strength. The same button head must not rotate or loosen when pressed repeatedly.
8. Run the game-controller electrical tests on regulated USB/bench 3.3 V power **before** adding battery charging.

**Mechanical status:** V4 is a corrected round-switch fitting prototype. Existing CAD solids and STL meshes were validated, but the shell has not been physically printed or checked against the actual switch nut and PCF8574 module.
