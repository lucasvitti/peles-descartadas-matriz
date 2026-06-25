#!/usr/bin/env python3
# Bench test: toggle the relay 3 times so you can confirm wiring works.
# Listen for the audible click and watch the relay's status LED.
#
# Wiring assumption:
#   Relay VCC  -> Pi physical pin 2  (5V)
#   Relay GND  -> Pi physical pin 6  (GND)
#   Relay IN/S -> Pi physical pin 7  (GPIO 4)
#
# JQC-3FF-SD-Z modules are active-LOW: pin LOW = coil energized = "click on".

from gpiozero import OutputDevice
from time import sleep

PIN = 4
relay = OutputDevice(PIN, active_high=False, initial_value=False)

print(f"GPIO {PIN} controlling relay. Cycling 3 times.")
print("Expect: faint click + onboard LED brightens when ON.\n")

for i in range(1, 4):
    print(f"Cycle {i}: ON  (pin LOW)")
    relay.on()
    sleep(2)
    print(f"Cycle {i}: OFF (pin HIGH)")
    relay.off()
    sleep(2)

print("\nDone. Relay should be in OFF state now.")
