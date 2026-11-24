# GestureGame ergonomic two-button grip

This FreeCAD model follows the supplied handle concept with a rounded thumb support, separate index and middle finger switches, a narrower waist, and a broad round foot. It is a two-piece, USB-powered fit prototype for the XIAO ESP32S3 Plus and GY-521.

| Feature | Model dimension |
| --- | --- |
| Enclosure height | 140 mm |
| Base pad | Ø70 mm nominal, approximately 8 mm high |
| Front-to-rear depth at 30 / 70 / 100 mm above the base | 42 / 45 / 44 mm at the design sections |
| Front-to-rear depth at the thumb tip section | 64.1 mm at 124 mm above the base |
| Index / middle switch center height | 98 / 74 mm |
| Switch hole and bezel | Ø12.3 mm through-hole for a Ø12 mm threaded switch with a Ø17.3 mm bezel |
| Switch seat and inner nut pocket | 3.1 mm nominal seat thickness, Ø19.2 mm pocket for a nominal Ø18 mm nut |
| Case fastening | Four M3 × 12 mm socket-head screws, Ø2.5 mm tapping pilots |
| Rear USB-C opening | 15.6 × 9.2 mm, checked against a 15 × 8.5 mm cable-grip gauge |

## Files

- [FreeCAD assembly](GestureGame_Ergonomic_Two_Button_Grip.FCStd) contains the two shell solids and separate nominal hardware references.
- [STEP](Grip_Shells.step) contains both enclosures in assembly orientation.
- [Finger shell STL](Finger_Shell.stl) and [palm shell STL](Palm_Shell.stl) are oriented with their joining faces on the build plate.
- [CAD source](build_grip.py) defines the profiles, button seats, and hardware clearances. Edit the dimensions there and regenerate with the FreeCAD Python runtime. In the FreeCAD Python console, run `import runpy; runpy.run_path("/absolute/path/to/build_grip.py", run_name="__main__")`.

## Fit and assembly

1. Slice both STLs and inspect the overhangs at the base, thumb crown, and internal shelves. Use the first print to verify finger reach and fit the actual switches and USB-C cable.
2. Install both switches in the finger shell and secure their nuts from inside. With the shell open, confirm room for the terminals and wire bends.
3. Mount the headerless XIAO on the palm shelf with a thin removable adhesive pad, with the USB-C connector facing the rear opening. Fix the GY-521 to the adjoining vertical landing with thin adhesive so it cannot shift during play. Check the populated boards and solder joints against the clearance before closing.
4. Wire the index switch to D7 (LEFT) and the middle switch to D3 (RIGHT), each with its other terminal to ground. The existing firmware uses internal pull-ups, so the unused D2 and D1 inputs can remain open. Use the existing [XIAO USB controller wiring](../../../../README.md#xiao-esp32s3-usb-controller) for the GY-521.
5. Tap the four pilots in the finger shell for M3 × 0.5, route wires clear of the seam, and close the case with four M3 × 12 mm screws. Recheck button operation and cable access on the assembled prototype.

FreeCAD checked both shells as valid single solids, with zero modeled interference between the shell halves and clearances for the nominal switches, retaining nuts, circuit boards, and plug. Both exported STLs were checked as single closed meshes. Actual hand fit, switch travel, soldered wiring, and print tolerances still need a physical fit test.
