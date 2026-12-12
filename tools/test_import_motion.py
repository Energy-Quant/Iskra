"""Small synthetic fixtures for the native artwork importer."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from tools.import_motion import (
    MATTE,
    bounds,
    decode,
    geometry,
    register_contact,
    remove_matte,
    render,
    smoothstep_route,
)


class MotionImportTest(unittest.TestCase):
    def test_slate_hole_and_dark_clothing(self):
        image = Image.new("RGB", (95, 105), MATTE)
        draw = ImageDraw.Draw(image)
        # Blue-black cloth detail is close to the key in color but enclosed.
        draw.rectangle((15, 15, 78, 91), fill=(34, 27, 32))
        draw.rectangle((21, 21, 37, 37), fill=(35, 36, 45))
        draw.rectangle((50, 42, 62, 70), fill=MATTE)
        # An exterior stripe of the textured slate has no opaque detail.
        draw.line((2, 0, 2, 104), fill=(37, 39, 46))
        imported = remove_matte(image)
        self.assertEqual(imported.getpixel((25, 25)), (35, 36, 45, 255))
        self.assertEqual(imported.getpixel((65, 77)), (34, 27, 32, 255))
        for point in [(2, 46), (5, 5), (53, 56)]:
            self.assertEqual(imported.getpixel(point)[3], 0)
        self.assertEqual(imported.getchannel("A").getbbox(), (15, 15, 79, 92))

    def test_grounded_motion_preserves_horizontal_motion(self):
        frames = []
        for dx in [0, 4, 8]:
            frame = Image.new("RGBA", (100, 160))
            ImageDraw.Draw(frame).rectangle((31 + dx, 15, 51 + dx, 144), fill="#a77264")
            frames.append(frame)
        scale, offsets = geometry(frames, "standing_idle", {}, "Classic")
        self.assertEqual(len(set(offsets)), 1)
        result = [
            bounds(register_contact(render(f, scale, off), "standing_idle"))
            for f, off in zip(frames, offsets)
        ]
        self.assertEqual([box[3] - 1 for box in result], [307] * 3)
        self.assertGreater(result[-1][0], result[0][0] + 10)

    def test_hand_and_sole_contacts(self):
        frame = Image.new("RGBA", (320, 320))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((80, 70, 145, 275), fill="#4a3b3e")
        draw.rectangle((47, 98, 89, 106), fill="#db9a78")
        wall = register_contact(frame, "wall_left_idle")
        self.assertEqual(wall.getpixel((13, 130))[3], 255)
        self.assertEqual(bounds(wall)[3] - 1, 307)
        grip = Image.new("RGBA", frame.size)
        ImageDraw.Draw(grip).rectangle((97, 30, 104, 60), fill="#db9a78")
        placed = register_contact(grip, "corner_top_right_idle")
        self.assertEqual(placed.getpixel((307, 13))[3], 255)

    def test_gif_exposure_timing(self):
        timing = [80, 40, 100, 60, 90, 150, 100, 40, 70]
        with TemporaryDirectory(dir=Path(__file__).parent) as work:
            path = Path(work) / "fixture.gif"
            frames = [Image.new("RGB", (8, 8), (20 * i, 40, 90)) for i in range(9)]
            frames[0].save(
                path, save_all=True, append_images=frames[1:], loop=0, duration=timing
            )
            entry = {
                "file": path.name,
                "size": [8, 8],
                "playback": "loop",
                "timing_ms": timing,
            }
            decoded, actual = decode(path, entry)
            self.assertEqual(len(decoded), 9)
            self.assertEqual(actual, timing)
            with self.assertRaisesRegex(ValueError, "timing mismatch"):
                decode(path, {**entry, "timing_ms": list(reversed(timing))})


    def test_route_endpoints_scale_and_baseline(self):
        # A route whose independently drawn junction idles differ in height
        # must interpolate its scale instead of freezing one fixed factor.
        boxes = [(0, 0, 50, 200)] * 4 + [(0, 0, 50, 220)] * 5
        targets = {
            "standing_idle": [None] * 7 + [(0, 0, 60, 210)],
            "floor_idle": [(0, 0, 60, 150)],
        }
        result = smoothstep_route("standing_to_floor", boxes, targets)
        scales = [factor for factor, _ in result]
        self.assertNotEqual(round(scales[0], 4), round(scales[-1], 4))
        self.assertAlmostEqual(scales[0], 210 / 200, places=3)
        self.assertAlmostEqual(scales[-1], 150 / 220, places=3)
        # Smoothstep endpoints are exact; intermediate frames stay between.
        self.assertTrue(all(scales[0] > s > scales[-1] for s in scales[1:-1]))
        # Through the real render+register pipeline the sole baseline holds.
        frames = []
        for box in boxes:
            frame = Image.new("RGBA", (60, 240))
            ImageDraw.Draw(frame).rectangle((10, 240 - box[3], 40, 239), fill="#a77264")
            frames.append(frame)
        real_boxes = [bounds(f) for f in frames]
        result = smoothstep_route("standing_to_floor", real_boxes, targets)
        scales = [factor for factor, _ in result]
        self.assertNotEqual(round(scales[0], 4), round(scales[-1], 4))
        for i, (factor, dx) in enumerate(result):
            offset = (dx, 308 - real_boxes[i][3] * factor)
            placed = register_contact(render(frames[i], factor, offset), "standing_to_floor")
            self.assertIn(bounds(placed)[3] - 1, (306, 307, 308))


if __name__ == "__main__":
    unittest.main()
