# Exercise Gaming Handle — V5 / Seamless Integrated Button Rail

## What changed from V4

The front face was previously assembled in CAD from **three separate mounting rings**, each with a Ø12.3 mm through-hole. They left small apparent gaps and narrow material connections between the rings and curved handle. V5 **replaces all rings with one elongated, lofted and fused mounting rail**, part of the front shell itself. There are no independent button plates, square paddles or gaps between ring pieces. Only the three intentional switch holes remain.

The handle still opens into **two clamshell halves** to allow installation and tightening the threaded switch nuts. The front-back enclosure assembly seam is deliberate and not an error.

## Button dimensions and positions (mm)

| Item | V5 | Notes |
|---|---:|---|
| Finger buttons | 3 | Round panel-mount threaded switches |
| Top thumb button | 1 | Same switch style |
| Through-holes | Ø12.3 | Based on nominal Ø12.0; 0.3 print allowance |
| Button head OD | Ø17.3 | User's product drawing |
| Button total length | 21 | User's product drawing |
| Finger switch center Z | 51 / 75 / 99 | Measured from handle base |
| Finger switch vertical center spacing | 24 | 24 mm pitch |
| Clearance between adjacent button HEADS | 6.7 | 24 - 17.3 mm |
| Clearance between adjacent assumed NUTS | 6.0 | Assumes Ø18 mm nut; verify actual |
| Continuous rail face width | 29.2 | ±14.6 mm from center |
| Continuous rail face length | 78 | Ends around z=36 and z=114 |
| Rail face wall thickness | 3.55 | From y=-21.70 to y=-18.15 |
| Internal nut recess width | 22.4 | Fits reference Ø18 mm nuts with 2.2 mm side clearance |
| Overall grip height | 139 | mm |
| Maximum body width | 40.2 | mm |

**Structural change:** one continuous mounting seat extends around and between all three holes. The rail is blended using a loft into the outer grip and **fused** into the single front-shell solid. The front rail is NOT a removable component. Head diameter and nut access were checked in CAD.

## Included files

- `Exercise_Handle_Controller_V5_Assembly.step`: STEP assembly with independent front and rear printable solids, plus non-printable switch/nut/electronics references.
- `step/`: front and rear editable STEP solids in assembled orientation.
- `stl/`: watertight STL shell exports oriented for printing.
- `Open_V5_in_FreeCAD.FCMacro`: imports the STEP, applies colors, saves a native `.FCStd` on your FreeCAD workstation.
- `generate_handle_v5.py`: CadQuery parametric source for editing body and button dimensions. Requires Python, CadQuery and OCP to run.
- `Round_Switch_Test_Coupon.stl`: trial holes Ø12.1, Ø12.3, Ø12.5 mm.
- `Exercise_Handle_V5_Seamless_Preview.png`: assembled/front/back/exploded views.

## CAD validation performed

- Front shell: valid single B-Rep solid, watertight printable STL.
- Rear shell: valid single B-Rep solid, watertight printable STL with refined mesh.
- Three Ø12.3 mm holes through the continuous mounting face.
- Reference switch bodies, reference Ø18 mm nuts, and button caps: zero calculated solid interference with the front shell in nominal CAD assembly.
- Provisional LiPo, ESP-01S, PCF8574 and regulator keep-out blocks: no shell-body overlap in the model.

**Still unverified physically:** real switch nut across-corners / across-flats size, thread depth and terminal lug length; actual circuit board dimensions, pouch battery and cable routing. The reference nut is modeled as an Ø18 mm ring, not an exact hex nut. The shell does not yet include final production mounting posts for the electronics. Check with a physical fit print before using the lithium battery.

## Recommended print and assembly sequence

1. Print the Ø12 mm hole test coupon first, choose the hole with an easy sliding fit.
2. Print front shell; install three round finger switches through the three holes, starting with the **middle** switch. Check that both neighboring nuts can be tightened, with tool clearance.
3. Check the gap between neighboring button heads (nominal 6.7 mm) with your finger in the natural grasp posture. The three-center pitch may be edited in `FINGER_Z` if your hand requires it.
4. Install thumb button into the top panel; tighten its inside nut before closing the case.
5. Verify contacts, solder lugs, wire strain-relief, ESP-01S / PCF8574, regulator and protected 1S cell fit with **insulation between battery and metal hardware**.
6. Install rear shell and check screws/assembly seam. Test buttons with 3.3 V regulated bench power before wiring battery.

**Electrical caution:** ESP-01S requires regulated 3.3 V, not directly a 1S LiPo that reaches 4.2 V. The charging board alone is not a regulator.
