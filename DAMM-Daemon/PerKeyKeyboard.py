#!/usr/bin/env python3
# Per-key USB keyboard of the Predator Helios 16 PH16-71 (Chicony 04F2:0117, "ACER USB-HID Gaming Keyboard").
#
# This keyboard has no four_zoned_kb in linuwu_sense and ignores the WMI lighting calls: its colors are set over its own
# vendor HID interface, the hidraw node whose report descriptor starts with usage page 0xFF02. Commands are 8-byte
# feature reports, the last byte a checksum; a per-key picture is 8 output reports of 64 bytes.

import fcntl
import glob
import os
import time
from typing import List, Tuple

HID_ID = "000004F2:00000117"
LIGHTING_USAGE_PAGE = b"\x06\x02\xff"

MAX_BRIGHTNESS = 50
SLOWEST = 11  # the speed byte runs from 0 (fastest) to 11 (slowest)
CELLS = 128  # LED number = column * 6 + row, columns from left to right
# The last LED column of zones 1-3; zone 4 is the rest (the numpad).
ZONE_LAST_COLUMN = (4, 8, 15)
# The controller drops the last report when they come faster than this.
REPORT_SPACING = 0.016
UPLOAD_SETTLE = 0.05

# DAMX mode -> (effect of the keyboard, takes a color, takes a direction). The keyboard has no shifting, zoom or meteor
# mode, so those get its nearest effect that runs by itself (several others only light while typing).
EFFECTS = {
    0: (1, True, False),    # Static
    1: (2, True, False),    # Breathing
    2: (8, False, False),   # Neon
    3: (3, False, True),    # Wave
    4: (5, True, False),    # Shifting: Snake
    5: (18, True, False),   # Zoom: Lightning, flashes that spread out
    6: (10, True, False),   # Meteor: Raindrop, drops that fall down the rows
    7: (38, True, False),   # Twinkling: Star
}


def find_device(class_dir: str = "/sys/class/hidraw", dev_dir: str = "/dev") -> str:
    """The hidraw node of the lighting interface, or "". The keyboard has four nodes with the same IDs."""
    for node in sorted(glob.glob(os.path.join(class_dir, "hidraw*"))):
        try:
            with open(os.path.join(node, "device", "uevent"), encoding="utf-8") as f:
                if HID_ID not in f.read().upper():
                    continue
            with open(os.path.join(node, "device", "report_descriptor"), "rb") as f:
                if f.read(len(LIGHTING_USAGE_PAGE)) == LIGHTING_USAGE_PAGE:
                    return os.path.join(dev_dir, os.path.basename(node))
        except OSError:
            continue
    return ""


def packet(*data: int) -> bytes:
    """Seven data bytes and their checksum."""
    return bytes(data) + bytes([0xFF - (sum(data) & 0xFF)])


def effect_packets(mode: int, speed: int, brightness: int, direction: int,
                   red: int, green: int, blue: int) -> List[bytes]:
    """The reports for a DAMX effect: speed 0-9, brightness 0-100, direction 1 (right to left) or 2 (left to right)."""
    effect, takes_color, takes_direction = EFFECTS[mode]
    if not takes_color:
        red = green = blue = 0
    speed_byte = SLOWEST - round(speed * SLOWEST / 9)
    direction_byte = 3 - direction if takes_direction else 1  # the keyboard's 1 is left to right
    return [
        packet(0xB1, 0, 0, 0, 0, 0, 0),
        packet(0x14, 0, 0, red, green, blue, 0),
        packet(0x08, 0x02, effect, speed_byte, _brightness(brightness), 0x01, direction_byte),
    ]


def zone_reports(zones: List[Tuple[int, int, int]]) -> List[bytes]:
    """The output reports that color the keyboard in four zones, left to right."""
    picture = bytearray()
    for cell in range(CELLS):
        zone = sum(cell // 6 > last for last in ZONE_LAST_COLUMN)
        picture += bytes((0, *zones[zone]))
    return [bytes(picture[i:i + 64]) for i in range(0, len(picture), 64)]


def set_effect(device: str, mode: int, speed: int, brightness: int, direction: int,
               red: int, green: int, blue: int):
    fd = os.open(device, os.O_RDWR)
    try:
        for report in effect_packets(mode, speed, brightness, direction, red, green, blue):
            _set_feature(fd, report)
    finally:
        os.close(fd)


def set_zones(device: str, zones: List[Tuple[int, int, int]], brightness: int):
    fd = os.open(device, os.O_RDWR)
    try:
        _set_feature(fd, packet(0x88, 0, 0, 0, 0, 0, 0))
        _get_feature(fd)
        _set_feature(fd, packet(0x12, 0, 0, 0x08, 0, 0, 0))
        for report in zone_reports(zones):
            os.write(fd, b"\x00" + report)
            time.sleep(REPORT_SPACING)
        time.sleep(UPLOAD_SETTLE)
        _set_feature(fd, packet(0x08, 0x02, 0x33, 0x05, _brightness(brightness), 0x08, 0x01))
    finally:
        os.close(fd)


def _brightness(percent: int) -> int:
    """0-100 to the keyboard's 0-50; any brightness above 0 stays lit."""
    return 0 if percent == 0 else max(1, round(percent * MAX_BRIGHTNESS / 100))


def _hidioc(number: int, length: int) -> int:
    # linux/hidraw.h: _IOC(_IOC_WRITE|_IOC_READ, 'H', number, length)
    return 3 << 30 | length << 16 | ord("H") << 8 | number


def _set_feature(fd: int, report: bytes):
    buf = bytearray(b"\x00" + report)  # report ID 0
    fcntl.ioctl(fd, _hidioc(0x06, len(buf)), buf)


def _get_feature(fd: int) -> bytes:
    buf = bytearray(9)
    fcntl.ioctl(fd, _hidioc(0x07, len(buf)), buf)
    return bytes(buf[1:])
