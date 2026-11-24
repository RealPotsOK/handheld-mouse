# Button handler documentation

- [Whole-project architecture](../../docs/ARCHITECTURE.md) - game-independent input fusion,
  safety, profiles, output adapters, deployment, and delivery sequence.
- [ESP-01S input integration](ESP01S_INPUT_INTEGRATION.md) - recommended firmware-to-host
  architecture, protocol, fail-safe behavior, configuration, and implementation phases.
- [Exercise Gaming Handle ESP-01S Detailed Plan](Exercise_Gaming_Handle_ESP01_Detailed_Plan.pdf) -
  mechanical, electrical, firmware, and validation plan for the physical controller.

## Three-button UDP prototype

`firmware/ESP01S_PCF8574_3Button_UDP` is the first end-to-end hardware test firmware. It creates
the setup network `GestureGame-ESP01-Test` (password `gesture-test`). Join that setup network from
a phone, open `http://192.168.4.1`, and enter the private LAN credentials and GestureGame computer
IP. The ESP then joins that LAN and unicasts the three debounced PCF8574 button bits to UDP port
4210. Start the host service with `GESTURE_HANDLE_ENABLED=true`.

The setup access point remains available for prototype reconfiguration. Production firmware should
disable it after provisioning and authenticate all unicast reports.

