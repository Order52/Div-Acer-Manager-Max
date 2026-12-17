#!/usr/bin/env python3
# Tests for PerKeyKeyboard.py against a fake sysfs and a fake device. No root or keyboard needed: python3 test_PerKeyKeyboard.py
import os
import tempfile
import unittest
from unittest import mock

import PerKeyKeyboard as kb

RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)


class PerKeyKeyboardTest(unittest.TestCase):
    def setUp(self):
        self.sysfs = tempfile.TemporaryDirectory()
        self.addCleanup(self.sysfs.cleanup)

    def node(self, name, hid_id, descriptor):
        device = os.path.join(self.sysfs.name, name, "device")
        os.makedirs(device)
        with open(os.path.join(device, "uevent"), "w") as f:
            f.write(f"DRIVER=hid-generic\nHID_ID=0003:{hid_id}\n")
        with open(os.path.join(device, "report_descriptor"), "wb") as f:
            f.write(descriptor)

    def test_finds_only_the_lighting_interface(self):
        self.assertEqual(kb.find_device(self.sysfs.name), "")
        self.node("hidraw0", "0000054C:00000CE6", b"\x06\x02\xff\x09\x01")
        self.node("hidraw1", "000004F2:00000117", b"\x05\x01\x09\x06\xa1\x01")
        self.node("hidraw2", "000004F2:00000117", b"\x06\x00\xff\x09\x01\xa1")
        self.assertEqual(kb.find_device(self.sysfs.name), "")
        self.node("hidraw3", "000004F2:00000117", b"\x06\x02\xff\x09\x01\xa1")
        self.assertEqual(kb.find_device(self.sysfs.name), "/dev/hidraw3")

    def test_packets_known_to_work(self):
        self.assertEqual(kb.packet(0xB1, 0, 0, 0, 0, 0, 0).hex(), "b10000000000004e")
        self.assertEqual(kb.packet(0x88, 0, 0, 0, 0, 0, 0).hex(), "8800000000000077")
        self.assertEqual(kb.packet(0x12, 0, 0, 0x08, 0, 0, 0).hex(), "12000008000000e5")

    def test_effects(self):
        prelude, color, effect = kb.effect_packets(0, 0, 100, 2, 255, 128, 0)
        self.assertEqual(prelude.hex(), "b10000000000004e")
        self.assertEqual(color[:7].hex(), "140000ff800000")
        self.assertEqual(effect[:7].hex(), "0802010b320101")
        # The wave takes a direction and no color.
        _, color, effect = kb.effect_packets(3, 9, 50, 2, 255, 128, 0)
        self.assertEqual(color[:7].hex(), "14000000000000")
        self.assertEqual(effect[:7].hex(), "08020300190101")
        self.assertEqual(kb.effect_packets(3, 9, 50, 1, 0, 0, 0)[2][6], 2)
        for mode in range(8):
            for speed in range(10):
                for report in kb.effect_packets(mode, speed, 100, 1, 1, 2, 3):
                    self.assertEqual(len(report), 8)
                    self.assertEqual(sum(report) & 0xFF, 0xFF)
                self.assertLessEqual(kb.effect_packets(mode, speed, 100, 1, 1, 2, 3)[2][3], 11)

    def test_brightness(self):
        self.assertEqual([kb._brightness(b) for b in (0, 1, 50, 100)], [0, 1, 25, 50])

    def test_zones_run_left_to_right(self):
        reports = kb.zone_reports([RED, GREEN, BLUE, WHITE])
        self.assertEqual([len(r) for r in reports], [64] * 8)
        picture = b"".join(reports)

        def color(column, row=0):
            cell = (column * 6 + row) * 4
            self.assertEqual(picture[cell], 0)
            return tuple(picture[cell + 1:cell + 4])

        self.assertEqual([color(c) for c in (0, 4)], [RED, RED])
        self.assertEqual([color(c) for c in (5, 8)], [GREEN, GREEN])
        self.assertEqual([color(c) for c in (9, 15)], [BLUE, BLUE])
        self.assertEqual([color(c) for c in (16, 20)], [WHITE, WHITE])
        self.assertEqual(color(4, 5), RED)
        self.assertEqual(color(5, 5), GREEN)

    def test_zone_upload_order(self):
        sent = []
        with mock.patch.object(kb.os, "open", return_value=99), \
                mock.patch.object(kb.os, "close") as close, \
                mock.patch.object(kb.os, "write", side_effect=lambda fd, data: sent.append(("out", data))), \
                mock.patch.object(kb, "_set_feature", side_effect=lambda fd, data: sent.append(("set", data))), \
                mock.patch.object(kb, "_get_feature", side_effect=lambda fd: sent.append(("get", b""))), \
                mock.patch.object(kb.time, "sleep"):
            kb.set_zones("/dev/hidraw3", [RED, GREEN, BLUE, WHITE], 40)
        self.assertEqual([kind for kind, _ in sent], ["set", "get", "set"] + ["out"] * 8 + ["set"])
        self.assertTrue(all(len(data) == 65 and data[0] == 0 for kind, data in sent if kind == "out"))
        self.assertEqual(sent[-1][1][:7].hex(), "08023305140801")
        close.assert_called_once_with(99)


if __name__ == "__main__":
    unittest.main()
