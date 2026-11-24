# Exercise Gaming Handle Controller — V1 (ESP-01 Wi-Fi)

**Status:** 3D-printable *fit prototype* and electrical architecture, not a validated finished electronic product. **Units: millimetres.**

## Files

- `Exercise_Handle_Controller_V1_Assembly.step`: complete 3D assembly, including shell, button caps, and **space-reservation solids** for the battery, boards, and switches. Open directly in FreeCAD with File > Open or Import.
- `step/`: STEP files for each physical printable part, retaining assembly coordinates.
- `stl/`: separated, print-bed-oriented STLs of two shell halves, four finger buttons and one thumb button.
- `open_in_FreeCAD.FCMacro`: run within FreeCAD to import assembly and **save an `.FCStd` project** in this folder. The STEP solids remain editable with FreeCAD Part operations, but are not an automatically generated PartDesign feature tree.
- `generate_handle.py`: CAD parameter/source file (CadQuery 2.8+). Modify dimensions near the top and rerun to regenerate all STEP/STL files. CAD regeneration requires Python/CadQuery, **not FreeCAD**.
- `Exercise_Handle_Preview.png`: assembled, front and exploded views.
- `BOM.csv`: preliminary sourcing list.

## Physical design

| Property | V1 nominal design |
|---|---|
| Overall shell height | ~132 mm (top button adds ~3 mm) |
| Grip maximum width | ~40 mm |
| Grip thickness | ~35–40 mm, depending on position |
| Shell wall | 2.6 mm |
| Mechanical construction | Two split front/back clamshells, four M2 nominal screw locations |
| Finger switches | 4, pressed by individual printed plungers |
| Top thumb switch | 1, pressed by a separate mushroom-style plunger |
| Finger button centers from bottom | 24, 49, 74, 99 mm |
| Finger switch openings | ~15.4 × 14.0 mm (rounded rectangular) |
| Top opening | 17.2 mm diameter |
| Battery space reservation | 28 × 7 × 45 mm **maximum nominal envelope** |
| ESP-01 space reservation | 14.3 × 7 × 24.8 mm **approximate**; connector and antenna clearance must be confirmed |
| Additional reserved PCBs | Button PCB, PCF8574 board, LiPo charger, buck-boost regulator |
| USB charging port | Access in bottom; separate panel-mounted USB-C connector is assumed |
| Power switch | Rear-side opening near bottom |
| Wrist strap | Rear/bottom integral lug with transverse hole |

**IMPORTANT:** Component envelopes are placeholders, not manufacturer-confirmed physical models. The actual ESP-01 module with header, protected LiPo, connectors, charger board and screw heads must be physically measured and checked before printing the final enclosure. Off-the-shelf charger boards can be larger than the space reserved here. The current model does not include finalized switch retention springs, PCB fasteners, battery adhesive clearance, cable channels, gasket or molded rubber grip. This is a useful fit-test model, not a production-ready mechanism.

## Suggested electronics and wiring

The ESP-01/ESP-01S has 2.4-GHz Wi-Fi but **no Bluetooth** and just two convenient general-purpose I/O pins. Use a **PCF8574** 8-bit I²C expander for five independent tactile buttons.

```text
Protected 1S LiPo (3.0–4.2 V during discharge/charge)
        |------------------> 1S LiPo charger <-- USB-C 5 V
        |
        +-- physical ON/OFF switch -- 3.3 V buck-boost regulator --> ESP-01S + PCF8574

ESP-01S GPIO0 --> PCF8574 SDA       with 4.7k pullup to 3.3V
ESP-01S GPIO2 --> PCF8574 SCL       with 4.7k pullup to 3.3V
ESP-01S GND   --> PCF8574 GND / button shared ground
ESP-01S 3V3   --> PCF8574 VDD (3.3V)
ESP-01S EN/CH_PD and RST require correct 3.3V pullups / reset wiring.

PCF8574 P0 --> finger button 1 --> GND
PCF8574 P1 --> finger button 2 --> GND
PCF8574 P2 --> finger button 3 --> GND
PCF8574 P3 --> finger button 4 --> GND
PCF8574 P4 --> top thumb button --> GND
PCF8574 A0/A1/A2 --> GND (7-bit address 0x20 for PCF8574, not PCF8574A)
```

Configure PCF8574 ports as inputs/high (write `0xFF`), then read active-low switches; debounce each for ~10–20 ms in firmware. Exact ESP-01 pin orientation varies by breakout; check the board silkscreen and datasheet before wiring. **GPIO0 and GPIO2 must remain HIGH during normal boot.** The I²C pullups satisfy this when correctly wired, but external devices must not pull those lines down at startup. To flash firmware, GPIO0 must be LOW at reset; allow an internal service/programming header. The USB-C *charging port* is **not** a USB ESP-01 programming port. Use a 3.3V USB-to-UART adapter for programming.

### Power and battery safety

- Do **not** attach raw LiPo positive (up to 4.2V) to the ESP-01 3.3V supply. Use a **regulated 3.3V** source.
- Choose a buck-boost board with at least **500mA peak output capability**, subject to checking the selected part's specifications and RF transient behavior. Include local bypassing and an appropriately sized bulk capacitor near ESP-01.
- Use a protected 1S LiPo (or suitable charger/protection circuit) and a charger correctly configured for the selected battery's safe charge current.
- The baseline charging circuit is intended for **charging with the controller switched off**. For charging while operating, replace it with a charger/power-path architecture designed for simultaneous load and charging.
- Don't place the Wi-Fi antenna against metal or a shielding PCB. Keep the top of the handle RF-transparent.
- Target a cell that fits the **28 × 7 × 45mm envelope including protection/tabs**, or modify the parametric housing. Battery capacity depends on the *actual* available cell, not merely the envelope.
- Runtime is uncertain before measurement. With a nominal 500–800mAh cell, expect roughly **a few hours** in continuously connected Wi-Fi mode. The ESP8266's typical operating-current reference is ~80mA; burst current is higher. Firmware and power conversion efficiency materially change runtime.

## PC communication architecture

1. ESP-01S connects to the same **2.4 GHz Wi-Fi LAN** as the Windows gaming PC.
2. It sends debounced five-button bitmasks via UDP: immediately when changed and a short keepalive e.g. 10–20Hz.
3. The PC-side exercise-gaming application merges the five button states with camera-derived walking and head-steering states.
4. The game adapter creates a single virtual controller presented to Diablo II: Resurrected.
5. **Safety:** clear all held buttons if no valid button packet is received for 250ms; stop virtual movement when tracking is lost or exercise steps cease. Add physical disabling of camera motion on PC controls.

Example network event (illustrative):

```json
{"version":1,"seq":1041,"buttons":19,"uptime_ms":12455}
```

The `buttons` field is an integer bitmask (`bit 0...4` = five buttons). A release is represented by a zero bit, not by continuing a previous hold. This is a controlled input accessory, **not a game bot**.

## Print and fit-testing guidance

1. Print `front_shell.stl` and `back_shell.stl` with the flat joint/seam down (already oriented in STLs). Try PETG or PLA for fit tests, 0.2mm layers, 0.4mm nozzle, and at least three perimeters. Preview any supports around boss holes and end slots in the slicer.
2. Print one finger button first and check sliding clearance in each opening. Printer shrinkage and layer height may require adjusting the slot/cap dimensions by 0.2–0.5mm.
3. Try the curved shell **without electronics** while gently walking in place. Confirm top button and finger centers match hand anatomy; resize or reposition the 25mm-spaced finger buttons if necessary. The 4th/little-finger button may be tiring for some users.
4. Validate four M2 screws with sacrificial test prints. Pre-drilling/heat-set inserts may be preferable for a robust final revision, but current geometry uses nominal pilot holes.
5. Test actual electronics mounting with a nonpowered mockup before connecting or charging a LiPo inside the enclosure.
6. Keep a wrist strap and make the game-control application able to release all buttons upon Wi-Fi loss.

## FreeCAD workflow

**Fast path:** Extract the ZIP, open `Exercise_Handle_Controller_V1_Assembly.step` in FreeCAD. The pieces should be selectable as separate solids; hide the rear shell to see internal component envelopes.

**Native FreeCAD project:** Keep `open_in_FreeCAD.FCMacro` and the assembly STEP in the same folder; execute the macro from the FreeCAD Macro menu. It will create `Exercise_Handle_Controller_V1.FCStd` locally. (FreeCAD itself is not installed in the rendering environment used to create these files, so the macro has not been executed here.)

**Change geometry:** Edit `TOTAL_HEIGHT`, `STATIONS`, `BUTTON_Z`, `WALL`, and button dimensions in `generate_handle.py`; run `python generate_handle.py` in a Python environment with CadQuery installed, then import the updated STEP. A true sketch-driven native FreeCAD feature tree can be constructed in a later iteration after the electronics are selected and hand fit is validated.

## Recommended V1 engineering tests

- All five buttons report independent states, including simultaneous holds.
- No accidental input during grip, walking, and light jogging.
- Module boots regardless of whether finger buttons are pressed.
- Wi-Fi disconnect reliably clears held buttons within the receiver timeout.
- Test peak-current-induced resets, cell protection and charger heat.
- Measure real battery runtime and strap durability.
- Verify top thumb reach, finger button force, cable clearance, and that the enclosure closes around **real components**.
