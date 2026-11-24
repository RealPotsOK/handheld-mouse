# Exercise Gaming Handle Controller — V2 (FreeCAD-compatible)

**Design status:** printable mechanical fit-test prototype, **not** a fully validated product. All measurements are **millimetres**.

## What's new in V2

- **Exactly four user buttons:** **three printed 11 × 11 mm square finger paddles**, plus **one top-mounted thumb button**.
- The three finger-paddle centres are at **Z = 43, 68, 93 mm** from the bottom, leaving the low grip free for the little finger.
- The paddles have rounded corners; the outside fingertip contact faces are nominally **11 × 11 mm**. The larger **14 × 14 mm internal retaining flanges** are intentionally not fingertip faces.
- The **thumb button** is a *commercial 12 mm threaded momentary switch* using a **12.4 mm nominal mounting bore**. Its orange representation in the STEP is a **non-printable placeholder**; it is **not** an additional printed paddle.
- The case is divided into **front and rear shell halves**, maintaining the sculpted, slightly curved handle shape from V1.
- Reserved volumes for **one 1S 3.7 V Li-ion/LiPo cell**, one ESP-01S, and one PCF8574 carrier. **Actual module dimensions are not yet known** and must be measured.
- A small volume for the **mandatory regulated 3.3 V power supply**, plus a **future optional 1S charger**, is also reserved; a bare 3.7 V LiPo cannot safely connect directly to the ESP-01S.
- The optional status-LED hole and switch/charging access opening are retained as V1-derived design provisions.

## Files to open in FreeCAD

| Path | What it contains |
|---|---|
| `Exercise_Handle_Controller_V2_Assembly.step` | Full multi-part assembly, including five printable parts and **reference-only** electronic envelopes; open directly in FreeCAD |
| `open_in_FreeCAD_V2.FCMacro` | Import the STEP assembly and save `Exercise_Handle_Controller_V2.FCStd` on your computer |
| `step/` | Five individual **editable B-rep STEP** files in assembly coordinates |
| `stl/` | Five print-bed-oriented STL files |
| `generate_handle_v2.py` | **Editable, dimension-driven CAD source** using Python/CadQuery |
| `Exercise_Handle_V2_Preview.png` | Assembly / front / exploded visualization |
| `BOM_V2.csv` | Component inventory and nominal space reservations |
| `FIT_TEST_CHECKLIST.md` | Print, fit and button-mechanism checks |

**Native `.FCStd` clarification:** A native FreeCAD application is not available in this environment, so I cannot run its document writer here. The package includes the CAD STEP assembly and a FreeCAD macro that creates `.FCStd` **when executed in your FreeCAD installation**. STEP solids can be modified using the FreeCAD Part workbench; the main *parametric* dimensions are editable in `generate_handle_v2.py` and must be regenerated.

### Open / convert

1. Unzip the entire package (keep the `.FCMacro` and `.step` in the **same folder**).
2. In FreeCAD, select **File → Open** and open `Exercise_Handle_Controller_V2_Assembly.step`.
3. To save a FreeCAD document, use **File → Save As** and select `.FCStd` — **or** execute `open_in_FreeCAD_V2.FCMacro`, which imports and saves it automatically.
4. Show/hide reference electronics as needed. Only print the files in the `stl/` folder.
5. For dimension changes, edit the parameter block at the beginning of `generate_handle_v2.py`, rerun it with Python/CadQuery, then reimport the regenerated STEP.

## Nominal external geometry

| Property | V2 |
|---|---|
| Height of printed shell | 132 mm |
| Maximum shell width | ~38–39 mm |
| Maximum shell thickness | ~38–40 mm |
| Shell wall | 2.6 mm |
| Finger-paddle visible face | **11 × 11 mm** (3 pieces) |
| Finger-paddle window | 11.6 × 11.6 mm |
| Finger-paddle retaining flange | 14 × 14 mm, on INSIDE of shell |
| Finger-paddle centre Z | 43, 68, 93 mm |
| Thumb switch | nominal **12 mm threaded** panel-mount type; hole Ø12.4 mm |
| Case closing screws | 4 × M2 nominal, check actual self-tapping / machine-screw dimensions |

## Electronics space reservations — **not sourcing dimensions**

| Component envelope | Reserved nominal dimensions | Notes |
|---|---:|---|
| 1S LiPo cell | **24 × 7 × 45 mm** | Smaller than old V1 28 mm reservation to avoid the curved side wall; must include pouch tabs/protection and safe clearance |
| ESP-01S | 15 × 8 × 25 mm | Bare module nominal; headers, antenna and socket may require larger space |
| PCF8574 carrier PCB | 18 × 4 × 20 mm | Small custom carrier/PCB only; commercially assembled PCF8574 breakout modules may be larger |
| 3.3 V regulator | 14 × 8 × 7 mm | **Mandatory** unless another verified component provides regulated 3.3 V with Wi-Fi peak current |
| Future 1S charger | 25 × 4 × 13 mm | Optional volume **only**; a particular charging board is NOT guaranteed to fit |
| Finger switch PCB | 13.5 × 1.6 × 74 mm | Placeholder; actual tactile switch and PCB positions still need a fit study |

**The 1S LiPo voltage changes roughly from 4.2 V full to its discharged cutoff. The ESP-01S needs a regulated ~3.3 V rail; do not connect it directly to the LiPo or a basic TP4056 protected output.** If a basic TP4056 charger is used later, set charge current for the selected cell and switch off while charging unless a proper load-sharing path is designed.

## Button mapping proposal

- PCF8574 **P0** → lower (ring finger) paddle → GND
- PCF8574 **P1** → middle paddle → GND
- PCF8574 **P2** → upper (index finger) paddle → GND
- PCF8574 **P3** → top thumb momentary switch → GND
- PCF8574 **P4** → optional status LED driver (depending on chosen LED schematic) or spare

I²C: ESP-01S **GPIO0 SDA**, **GPIO2 SCL**; 3.3 V pull-ups required, and both must stay HIGH during normal ESP8266 boot. **The LED is not a fifth button.** Retain 3.3 V power, common ground and RF-antenna clearance.

## Mechanical and safety limitations

- This iteration proves gross enclosure sizing and visual form. It is **not yet an exact snap-fit mechanism**. Printed plunger clearance (0.3 mm per side nominal), shell wall thickness, retaining lip clearance, switch actuation depth and the board mounts all require test prints.
- The top panel button is shown as a reference solid, not a printable part. Verify the manufacturer's **thread, nut diameter, terminal clearance and mounting thickness** before installing.
- No battery pocket adhesive shelf or crash protection has been finalized; use nonconductive mounting, protect the pouch against screw tips, avoid sharp printed edges, and confirm vent/thermal behavior.
- A LiPo cell without appropriate discharge protection is not recommended. Battery charger fit, port position, power-switch geometry and chosen voltage regulator require real measurements.
- **Do not use a raw 1S battery with an ESP-01S.** Confirm 3.3 V rail under Wi-Fi transmit peaks before inserting the MCU.
- A wrist strap is retained for use during walking-in-place, but the lug and printed material need mechanical load testing.
- Keep the ESP-01S antenna clear of conductive parts, the battery protection PCB and metal buttons where practical.

## Next steps

1. Measure your **exact battery** dimensions including protection tabs and leads.
2. Measure the actual **PCF8574 board** (not merely the chip), ESP-01S with connector, and three 11 mm switch mechanisms.
3. Print front shell plus **one** paddle first. Check travel and finger spacing.
4. Fit all electronic modules and verify charging/switch access, then revise enclosures in the CAD source.
5. Print both shells and three paddles; test assembled grip and all four physical buttons.
