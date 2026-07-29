# PawPrintLib

A high-level, asynchronous Python library for controlling and reading the DG-Lab Paw Print wireless button sensor over Bluetooth Low Energy (BLE).

## Installation

```bash
pip install pawprint-lib
```

## Quick Example

```python
import asyncio
from pawprint import PawPrintController, Color

async def on_button_change(controller, is_pressed):
    if is_pressed:
        print("Button pressed!")
        await controller.set_button_visuals(Color.RED, Color.RED, Color.YELLOW, 2)
    else:
        print("Button released!")
        await controller.set_button_visuals(Color.GREEN, Color.GREEN, Color.CYAN, 1)

async def main():
    controller = PawPrintController()
    controller.on_button_change = on_button_change
    await controller.connect()
    while controller.is_connected:
        await asyncio.sleep(1.0)

asyncio.run(main())
```
