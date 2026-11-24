# GestureGame controller handoff

[Project handoff](../HANDOFF.md) · November 20, 2026

The handheld controller adds physical buttons and optional wrist input to GestureGame. Two prototypes serve different roles. The ESP-01S and PCF8574 send three button states to the Python host over Wi-Fi. The ESP32 and MPU-6050 send wrist rotation and button states to the browser over BLE.

## Firmware and bench status

| Item | Work completed and location |
| --- | --- |
| ESP-01S bench test | Bench and Wi-Fi test sketches were built. The Wi-Fi test was flashed and the user confirmed basic operation, including PCF8574 detection and all three buttons reporting. [Bench sketch](firmware/ESP01S_PCF8574_3Button_BenchTest/), [Wi-Fi test sketch](firmware/ESP01S_PCF8574_3Button_WiFiTest/), [bench test plan](docs/ESP01S_PCF8574_Three_Button_Test_Plan.pdf) |
| ESP-01S to host | The three-button prototype sketch provisions over a setup access point and sends UDP snapshots to port `4210`. The host receiver has a three-packet activation threshold, a 250 ms stale timeout, and optional HMAC verification. The prototype sketch sends unsigned reports. [UDP sketch](firmware/ESP01S_PCF8574_3Button_UDP/), [setup notes](docs/README.md), [protocol](docs/ESP01S_INPUT_INTEGRATION.md), [receiver](../src/gesture_game/handle.py) |
| XIAO ESP32S3 USB controller | Wired on a breadboard on November 20 with a GY-521 (MPU-6050 at 0x68) and four buttons (AIM D2, LEFT D1, RIGHT D7, SCROLL D3). The wiring test confirmed the IMU and all four buttons. The controller firmware streams 200 Hz binary frames over USB serial and was verified end to end with the Python receiver (200 Hz, no CRC errors or sequence gaps). [Controller firmware](firmware/XIAO_ESP32S3_Controller/), [wiring test](firmware/XIAO_ESP32S3_WiringTest/), [receiver](../src/gesture_game/controller.py), [wiring and setup](../README.md#xiao-esp32s3-usb-controller) |
| ESP32 and MPU-6050 | The sketch streams relative rotation and four button states. The documented generic ESP32-C6 and ESP32-S3 builds used Espressif Arduino core 3.3.12. Desktop Chrome connects from the Run Lab. BLE action buttons drive in-page actions. [BLE sketch](firmware/ESP32_MPU6050_BLE_Handle/), [wiring and pairing](../README.md#bluetooth-head-and-wrist-aiming) |

## CAD and enclosure files

- The latest sculpted grip has a continuous curved crown, two shell halves, four round switch mounts, a XIAO ESP32S3 Plus mount, and nine reference sections. The CAD was reopened and both shell halves were verified as closed solids. Switches, retaining nuts, the board mount, and the charging cable were checked for clearance in CAD. The unseen side was inferred from a single concept view. [Latest FreeCAD model](docs/cads/GestureGame_Sculpted_Four_Button_Grip.FCStd)
- Earlier native models include the [swept grip](docs/cads/GestureGame_Swept_Four_Button_Grip.FCStd), [hand-fit grip](docs/cads/GestureGame_Hand_Fit_Grip.FCStd) with [STEP export](docs/cads/GestureGame_Hand_Fit_Grip.step), and [XIAO board layout](docs/cads/GestureGame_Grip_XIAO_ESP32S3_Plus.FCStd). The full [CAD folder](docs/cads/) also contains earlier four-finger and three-button designs.
- The earlier V5 clamshell has a continuous finger-button rail, printable shells, a switch fit coupon, a STEP assembly, and a CadQuery generator. Use its own fit check for that revision. [V5 package](docs/cads/Exercise_Handle_Controller_V5_Seamless/), [V5 fit check](docs/cads/Exercise_Handle_Controller_V5_Seamless/FIT_CHECK.md)

The workspace copy of the sculpted revision is the `.FCStd` file. Its comparison image is in `/Users/jerryca/.codex/visualizations/2026/11/19/01a1f3a8-134f-7b62-8a45-52d8d0e26da3/sculpted-grip-comparison.png`. The build script and finishing macro were in `/tmp/grip-sculpt.Nt0AJo/` when this handoff was written. That temporary directory may be cleared.

## Remaining physical checks

Record ESP-01S press and release counts, held and simultaneous presses, power-cycle recovery, and end-to-end UDP delivery to the host. Pair a physical BLE handle with Chrome and verify aiming, simultaneous action presses, and disconnect recovery. For the sculpted grip, fit-test the printed shells with the actual switches, board, cable, and wiring before treating nominal CAD clearances as manufacturing tolerances.
