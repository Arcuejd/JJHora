"""Offline branding checks. The two widget tests require an available display."""
import struct
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import brand
from controls import Timeline
from transcript import load_sub


class IdentityTests(unittest.TestCase):
    def test_assets(self):
        sizes = {'jjhora-header.png': (196,50), 'jjhora-mark.png': (34,34)}
        sizes.update({f'icon-{n}.png':(n,n) for n in (16,32,64,128,256)})
        for filename, expected in sizes.items():
            data = (brand.ASSETS / filename).read_bytes()
            self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(struct.unpack('>II',data[16:24]),expected)
        ico = (brand.ASSETS / 'JJHora.ico').read_bytes()
        reserved,kind,count = struct.unpack_from('<HHH',ico)
        self.assertEqual((reserved,kind),(0,1))
        self.assertTrue({16,32,48,256}.issubset({ico[6+i*16] or 256 for i in range(count)}))

    def test_sample(self):
        sample = brand.ASSETS.parent / '示例字幕.srt'
        self.assertIn(brand.NAME,load_sub(sample)[0][2])
        self.assertIn(brand.VERSION,(sample.parent/'README.md').read_text(encoding='utf8'))

    def gui(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        return root

    def test_brand_window(self):
        root = self.gui()
        brand.set_icons(root)
        self.assertEqual(len(root.brand_icons),5)
        logo = brand.logo(root)
        self.assertEqual(logo.image.width(),196)
        self.assertEqual(brand.logo(root,compact=True).image.width(),34)
        self.assertIs(brand.about(root),brand.about(root))
        root.about_jjhora.destroy()
        with tempfile.TemporaryDirectory() as tmp,patch.object(brand,'ASSETS',Path(tmp)):
            self.assertEqual(brand.logo(root)['text'],brand.NAME)

    def test_timeline(self):
        root = self.gui()
        bar = Timeline(root,100)
        bar.pack()
        for v,w in ((28,0.28),(101,1.0)):
            bar.set(v)
            self.assertAlmostEqual(float(bar.fill.place_info()['relwidth']), w)
        bar.set(0)
        self.assertFalse(bar.fill.place_info())
