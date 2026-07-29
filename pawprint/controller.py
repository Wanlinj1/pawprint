"""
PawPrintLib
===========

A high-level, asynchronous Python library for controlling and reading the
DG-Lab Paw Print V1.1 wireless button sensor over Bluetooth Low Energy (BLE).

This library provides a robust interface to the device, featuring built-in
hardware debounce logic to prevent false triggers, and high-level methods
to manage LED colors and button states effortlessly.

Requirements
------------
- bleak (for BLE communication)
- Python 3.7+

Example
-------
Here is a quick example of how to use the `PawPrintController` class:

.. code-block:: python

    import asyncio
    from pawprint_lib import PawPrintController, Color

    async def on_connected(controller: PawPrintController):
        print("Device connected and ready.")
        # Set initial visuals: Blue center, slowly blinking Cyan/Blue on the sides
        await controller.set_button_visuals(
            main_color=Color.BLUE,
            shoulder_color1=Color.BLUE,
            shoulder_color2=Color.CYAN,
            blink_speed=1
        )

    async def on_button_change(controller: PawPrintController, is_pressed: bool):
        if is_pressed:
            print("Button pressed!")
            # Change visuals when pressed: Red center, fast blinking Red/Yellow
            await controller.set_button_visuals(
                main_color=Color.RED,
                shoulder_color1=Color.RED,
                shoulder_color2=Color.YELLOW,
                blink_speed=2
            )
        else:
            print("Button released!")
            # Revert to idle visuals
            await controller.set_button_visuals(
                main_color=Color.BLUE,
                shoulder_color1=Color.BLUE,
                shoulder_color2=Color.CYAN,
                blink_speed=1
            )

    async def main():
        # Initialize the controller (auto-discovers by name if address is None)
        controller = PawPrintController(name="47L120300")

        # Assign callbacks
        controller.on_connected = on_connected
        controller.on_button_change = on_button_change

        try:
            await controller.connect()
            # Keep the script running while connected
            while controller.is_connected:
                await asyncio.sleep(1.0)
        except KeyboardInterrupt:
            pass
        finally:
            if controller.is_connected:
                await controller.disconnect()

    if __name__ == "__main__":
        asyncio.run(main())
"""

import asyncio
import logging
import inspect
import time
from dataclasses import dataclass
from bleak import BleakClient, BleakScanner

logger = logging.getLogger("PawPrintLib")

# Bluetooth characteristic UUIDs according to the V1.1 specification
UUID_WRITE = "0000150a-0000-1000-8000-00805f9b34fb"
UUID_NOTIFY = "0000150b-0000-1000-8000-00805f9b34fb"


class Color:
    """
    Color constants for the device's indicators.
    Used for both the main center LED and the shoulder LEDs.
    """

    OFF = 0x00  # Turned off
    YELLOW = 0x01  # Yellow
    RED = 0x02  # Red
    PURPLE = 0x03  # Purple
    BLUE = 0x04  # Blue
    CYAN = 0x05  # Cyan
    GREEN = 0x06  # Green
    WHITE = 0x07  # White


@dataclass
class D0Data:
    """
    Data structure for D0 mode (Direct physical data transmission).
    The device sends this packet 10 times per second.
    """

    button_pressed: bool
    acceleration: int
    angle_x: int
    angle_y: int
    angle_z: int
    voltage: float


@dataclass
class TriggerEvent:
    """
    Data structure for a trigger event.
    Passed to low-level callbacks like `on_trigger` and `on_param_change`.
    """

    event_id: int
    parameter: int


class PawPrintController:
    """
    Main controller class for the DG-Lab Paw Print V1.1.
    Includes built-in automatic contact debounce logic to ensure stable state transitions.
    """

    def __init__(self, address: str = None, name: str = "47L120300"):
        """
        Initializes the controller.

        :param address: The MAC address of the device. If None, scans for the device by name.
        :param name: The Bluetooth name of the device to scan for.
        """
        self.address = address
        self.name = name
        self.client = None
        self.is_connected = False
        self.battery = 0

        # --- Callbacks ---
        # High-level, stable button state callback
        self.on_button_change = None  # def callback(controller, is_pressed: bool)

        # Low-level, raw packet callbacks
        self.on_connected = None
        self.on_disconnected = None
        self.on_battery_update = None
        self.on_d0_data = None
        self.on_trigger = None
        self.on_trigger_cancel = None
        self.on_param_change = None

        # --- Internal debounce state ---
        self._button_pressed = False
        self._last_button_state = False
        self._last_debounce_time = 0.0
        self._is_initialized = False
        self._debounce_task = None

    async def _fire_callback(self, callback, *args):
        """
        Internal method. Safely invokes a callback.
        Supports both synchronous and asynchronous (coroutine) callbacks.
        """
        if not callback:
            return
        if inspect.iscoroutinefunction(callback):
            asyncio.create_task(callback(self, *args))
        else:
            callback(self, *args)

    async def _notification_handler(self, sender, data: bytearray):
        """
        Internal method. Parses incoming BLE notification packets.
        """
        if len(data) == 0:
            return

        msg_head = data[0]

        if msg_head == 0x51:
            self.battery = data[3]
            logger.debug(f"Battery: {self.battery}%")
            await self._fire_callback(self.on_battery_update, self.battery)

        elif msg_head == 0xD0:
            if len(data) >= 9:
                d0 = D0Data(
                    button_pressed=(data[3] != 0x00),
                    acceleration=data[4],
                    angle_x=self._to_signed_byte(data[5]),
                    angle_y=self._to_signed_byte(data[6]),
                    angle_z=self._to_signed_byte(data[7]),
                    voltage=round(data[8] / 100.0, 2),
                )
                await self._fire_callback(self.on_d0_data, d0)

        elif msg_head == 0x5A:  # Trigger activated
            evt = TriggerEvent(event_id=data[2], parameter=data[3])
            await self._fire_callback(self.on_trigger, evt)
            self._last_debounce_time = time.time()
            await self._handle_button_state(is_pressed=True)

        elif msg_head == 0x5B:  # Trigger cancelled
            evt = TriggerEvent(event_id=data[2], parameter=0)
            await self._fire_callback(self.on_trigger_cancel, evt)
            self._last_debounce_time = time.time()
            await self._handle_button_state(is_pressed=False)

        elif msg_head == 0x5C:  # Parameter changed
            evt = TriggerEvent(event_id=data[2], parameter=data[3])
            await self._fire_callback(self.on_param_change, evt)

    async def _handle_button_state(self, is_pressed: bool):
        """
        Internal debounce engine logic.
        Implements a classic "wait for silence" algorithm to filter out hardware contact bounce.
        """
        if not self._is_initialized:
            return

        current_time = time.time()

        # Save the freshest button state
        self._last_button_state = is_pressed

        # If the timer is not already running, start a background check for silence
        if self._debounce_task is None:
            self._debounce_task = asyncio.create_task(self._finalize_button_state())

    async def _finalize_button_state(self):
        """
        Internal task. Waits for silence (no new packets) for 60ms,
        then confirms the state change and fires the high-level callback.
        """
        while True:
            await asyncio.sleep(0.060)
            current_time = time.time()
            if current_time - self._last_debounce_time >= 0.060:
                break

        confirmed_state = self._last_button_state

        if self._button_pressed != confirmed_state:
            self._button_pressed = confirmed_state
            # Pass self (controller) and confirmed_state (is_pressed) to the callback
            await self._fire_callback(self.on_button_change, confirmed_state)

        self._debounce_task = None

    def _to_signed_byte(self, b):
        """Internal method. Converts an unsigned byte (0-255) to a signed byte (-128 to 127)."""
        return b - 256 if b > 127 else b

    async def connect(self):
        """
        Scans for the device (if no address provided) and connects to it.
        Automatically initializes the device into a neutral state to prevent disconnection.
        """
        if not self.address:
            logger.info(f"Searching for {self.name}...")
            devices = await BleakScanner.discover(timeout=10.0)
            for d in devices:
                if d.name and self.name in d.name:
                    self.address = d.address
                    break
            if not self.address:
                raise Exception(f"Device {self.name} not found!")

        logger.info(f"Connecting to {self.address}...")
        self.client = BleakClient(
            self.address,
            disconnected_callback=lambda c: asyncio.create_task(self._on_disconnect()),
        )
        await self.client.connect()
        self.is_connected = True

        await self.client.start_notify(UUID_NOTIFY, self._notification_handler)
        await self.set_mode_none()

        logger.info("Successfully connected!")
        self._is_initialized = True
        await self._fire_callback(self.on_connected)

    async def _on_disconnect(self):
        """Internal method triggered upon device disconnection."""
        self.is_connected = False
        self._is_initialized = False
        logger.warning("Device disconnected!")
        await self._fire_callback(self.on_disconnected)

    async def disconnect(self):
        """Gracefully disconnects from the device."""
        if self.client and self.is_connected:
            await self.client.disconnect()

    async def _send_command(self, payload: bytearray):
        """Internal method. Sends raw bytes to the write characteristic."""
        if not self.is_connected:
            raise Exception("Not connected!")
        await self.client.write_gatt_char(UUID_WRITE, payload, response=False)

    async def _send_50(self, color: int, mode: int, settings: bytes):
        """Internal method. Base sender for 0x50 commands (Mode/Color changes)."""
        if len(settings) != 14:
            raise ValueError("Settings must be exactly 14 bytes")
        await self._send_command(bytearray([0x50, color, mode]) + settings)

    # =====================================================================
    #                     PUBLIC CONTROL COMMANDS
    # =====================================================================

    async def set_mode_none(self, color: int = Color.PURPLE):
        """
        Sets the device to an empty mode.
        Used for maintaining the Bluetooth connection without active triggers.

        :param color: The color for the main indicator (default: PURPLE).
        """
        await self._send_50(color, 0x00, bytes(14))

    async def set_mode_d0(self, color: int = Color.PURPLE):
        """
        Sets the device to D0 mode (Direct data transmission).
        The device will send physical sensor data 10 times per second.
        Data is received via the `on_d0_data` callback.

        :param color: The color for the main indicator (default: PURPLE).
        """
        await self._send_50(color, 0xD0, bytes(14))

    async def set_mode_press_lift(
        self,
        event_id: int = 1,
        color: int = Color.GREEN,
        trigger_on_lift: bool = False,
        param_up_speed: int = 0,
        param_down_val: int = 0,
        param_down_speed: int = 0,
        param_up_val: int = 0,
    ):
        """
        Sets the device to Press/Lift trigger mode.
        When the button state changes, the stable `on_button_change` callback is fired.

        :param event_id: The event ID (1-24) reported in raw triggers.
        :param color: The color for the main indicator.
        :param trigger_on_lift: If False, triggers on press. If True, triggers on lift.
        :param param_up_speed: Speed at which the parameter increases while held (1-120).
        :param param_down_val: Immediate parameter decrease value upon release.
        :param param_down_speed: Speed at which the parameter decreases after release.
        :param param_up_val: Immediate parameter increase value upon trigger.
        """
        settings_byte = (0b1 if trigger_on_lift else 0b0) << 7
        settings = bytearray(
            [
                event_id,
                settings_byte,
                param_up_speed,
                param_down_val,
                param_down_speed,
                param_up_val,
            ]
        )
        settings += bytes(8)
        await self._send_50(color, 0x05, settings)

    async def set_shoulder_led_solid(self, color: int):
        """
        Sets the shoulder LEDs to a solid, constant color.

        :param color: The color to display.
        """
        await self._send_command(bytearray([0x70, color]))

    async def set_shoulder_led_blink(self, color1: int, color2: int, speed: int = 0x01):
        """
        Sets the shoulder LEDs to blink between two colors.

        :param color1: The first color.
        :param color2: The second color.
        :param speed: Blink speed. 1 = slow, 2 = fast, 3 = stop blinking.
        """
        await self._send_command(bytearray([0x70, color1, color2, speed]))

    async def set_button_visuals(
        self,
        main_color: int,
        shoulder_color1: int = None,
        shoulder_color2: int = None,
        blink_speed: int = 0,
    ):
        """
        High-level command to simultaneously change the main indicator color and shoulder LEDs.
        This re-applies the press/lift mode internally, so it is safe to call on every state change.

        :param main_color: The color for the main center indicator.
        :param shoulder_color1: The first color for the shoulder LEDs. If None, shoulder LEDs are turned off.
        :param shoulder_color2: The second color for blinking (optional).
        :param blink_speed: Blink speed if two colors are provided (1=slow, 2=fast).
        """
        # 1. Change main indicator color and re-apply mode 0x05
        await self.set_mode_press_lift(color=main_color)
        await asyncio.sleep(
            0.05
        )  # Short delay to allow the hardware to process the mode change

        # 2. Manage shoulder LEDs
        if shoulder_color1 is not None and shoulder_color2 is not None:
            await self.set_shoulder_led_blink(
                shoulder_color1, shoulder_color2, blink_speed
            )
        elif shoulder_color1 is not None:
            await self.set_shoulder_led_solid(shoulder_color1)
        else:
            await self.set_shoulder_led_solid(Color.OFF)
