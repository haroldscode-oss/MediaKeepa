"""Local mask tests. No network or downloaded model is needed."""
from io import BytesIO
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import local_background as bg


class BackgroundTests(unittest.TestCase):
    def test_solid_interior_is_protected_without_filling_cutouts(self):
        p = np.ones((100, 100), dtype=np.float32)
        p[40:44, 40:44] = 0.6
        p[60:63, 60:63] = 0.0
        p[:, :10] = 0
        p[:, 10] = 0.5
        a = bg.protect_foreground(p)
        self.assertGreater(a[41, 41], 0.8)
        self.assertTrue(np.all(a[60:63, 60:63] == 0))
        self.assertTrue(np.array_equal(a[:, :11], p[:, :11]))

    def test_color_guidance_reduces_edge_error(self):
        x = np.arange(256, dtype=np.float32)
        mask = np.tile(np.clip((x - 124.5) / 6, 0, 1), (96, 1))
        truth = x >= 128
        # A sharp color boundary in the original, blurred in the model prediction.
        colors = np.where(truth[:, None], [184, 175, 116], [45, 68, 54])
        rgb = Image.fromarray(np.tile(colors, (96, 1, 1)).astype(np.uint8))
        refined = np.asarray(bg.refine(rgb, mask)) / 255.0
        self.assertLess(np.abs(refined - truth).mean(), np.abs(mask - truth).mean() * 0.85)
        self.assertEqual(refined.min(), 0)
        self.assertEqual(refined.max(), 1)

    def test_thin_soft_strands_and_source_alpha(self):
        p = np.zeros((80, 80), dtype=np.float32)
        p[0:60, 10] = 0.55
        p[30:, 35:] = 1
        rgba = np.full((80, 80, 4), 150, dtype=np.uint8)
        rgba[:, :35, 3] = 255
        rgba[52, 52, 3] = 0
        a = np.asarray(bg.refine(Image.fromarray(rgba), p))
        self.assertTrue(np.all((a[:60, 10] >= 139) & (a[:60, 10] <= 141)))
        self.assertEqual(a[51, 51], 150)
        self.assertEqual(a[52, 52], 0)
        self.assertTrue(np.all(a <= rgba[:, :, 3]))

    def test_no_visible_tile_seams(self):
        noise = np.random.default_rng(23)
        rgb = Image.fromarray(noise.integers(0, 256, (245, 358, 3), dtype=np.uint8))
        mask = noise.random((112, 160), dtype=np.float32)
        reference = np.asarray(bg.refine(rgb, mask), dtype=int)
        with patch.object(bg, "TILE", 80):
            tiled = np.asarray(bg.refine(rgb, mask), dtype=int)
        self.assertLessEqual(np.abs(reference - tiled).max(), 1)

    def test_exif_rotation_and_original_colors(self):
        img = Image.new("RGB", (40, 70), (4, 10, 20))
        exif = Image.Exif()
        exif[274] = 6
        source = BytesIO()
        img.save(source, "PNG", exif=exif)
        with patch.object(bg, "predict", return_value=np.ones((8, 8), dtype=np.float32)):
            data = bg.remove(source.getvalue())
        with Image.open(BytesIO(data)) as saved:
            self.assertEqual(saved.size, (70, 40))
            self.assertEqual(saved.getpixel((15, 10)), (4, 10, 20, 255))


if __name__ == "__main__":
    unittest.main()
