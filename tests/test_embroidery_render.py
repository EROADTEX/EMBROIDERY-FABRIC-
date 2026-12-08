import os
import tempfile
import unittest

import numpy as np
from PIL import Image

from embroidery_render.design import camellia_pattern, write_samples
from embroidery_render.dsb import read_dsb
from embroidery_render.dst import build_header, decode_record, encode_record, read_dst, write_dst
from embroidery_render.fabric import parse_fabric
from embroidery_render.pattern import Command, Kind, Pattern
from embroidery_render.render import _frame, _segments, render_pattern


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class FormatTests(unittest.TestCase):
    def test_dst_delta_roundtrip(self):
        for dx, dy in ((0, 0), (1, 0), (0, 1), (-1, 0), (0, -1), (10, -7), (121, -121), (-40, 41), (81, 3)):
            command = decode_record(encode_record(dx, dy, Kind.STITCH))
            self.assertEqual((command.kind, command.dx, command.dy), (Kind.STITCH, dx, dy))

    def test_dst_commands(self):
        self.assertEqual(decode_record(encode_record(4, -2, Kind.JUMP)).kind, Kind.JUMP)
        self.assertEqual(decode_record(encode_record(0, 0, Kind.COLOR)).kind, Kind.COLOR)
        self.assertIsNone(decode_record(encode_record(0, 0, Kind.END)))
        # Hand-checked Tajima bits: +1 X and +1 Y is byte0 bits 0 and 7, stitch flags 0x03.
        self.assertEqual(encode_record(1, 1, Kind.STITCH), bytes((0x81, 0x00, 0x03)))

    def test_header_is_512(self):
        header = build_header(Pattern(name="CAMELLIA", commands=[Command(Kind.END)]))
        self.assertEqual(len(header), 512)
        self.assertTrue(header.startswith(b"LA:CAMELLIA"))
        self.assertIn(b"\x1a", header)

    def test_repo_samples_match_generator(self):
        expect = [(c.kind, c.dx, c.dy) for c in camellia_pattern().commands]
        for name, reader in (("flower.dst", read_dst), ("flower.dsb", read_dsb)):
            loaded = reader(os.path.join(ROOT, "samples", name))
            self.assertEqual([(c.kind, c.dx, c.dy) for c in loaded.commands], expect)
            self.assertEqual(loaded.name, "CAMELLIA")

    def test_dst_and_dsb_roundtrip_pattern(self):
        pattern = camellia_pattern()
        self.assertGreater(sum(c.kind is Kind.STITCH for c in pattern.commands), 400)
        with tempfile.TemporaryDirectory() as directory:
            dst_path = os.path.join(directory, "flower.dst")
            dsb_path = os.path.join(directory, "flower.dsb")
            write_dst(pattern, dst_path)
            from embroidery_render.dsb import write_dsb

            write_dsb(pattern, dsb_path)
            for reader, path in ((read_dst, dst_path), (read_dsb, dsb_path)):
                loaded = reader(path)
                got = [(c.kind, c.dx, c.dy) for c in loaded.commands]
                expect = [(c.kind, c.dx, c.dy) for c in pattern.commands]
                self.assertEqual(got, expect)

    def test_dsb_sign_and_color_bits(self):
        from embroidery_render.dsb import encode_record as encode_dsb
        from embroidery_render.dsb import _classify

        self.assertEqual(_classify(0x80, 10, 4).kind, Kind.STITCH)
        self.assertEqual((_classify(0xC0, 0, 0).dx, _classify(0xA0, 3, -5).dy), (0, -5))
        # 0xC0 is stitch with Y sign. Decode is applied by the reader before classify;
        # here the signed values are passed in.
        jump = _classify(0xA1, -3, 5)
        self.assertEqual((jump.kind, jump.dx, jump.dy), (Kind.JUMP, -3, 5))
        self.assertEqual(_classify(0xE8, 0, 0).kind, Kind.COLOR)
        self.assertEqual(_classify(0xE9, 0, 0).needle, 1)
        self.assertEqual(_classify(0xF8, 0, 0).kind, Kind.END)
        self.assertEqual(_classify(0x8A, 0, 0).kind, Kind.NEEDLE)
        self.assertEqual(_classify(0x8A, 0, 0).needle, 2)
        stitched = encode_dsb(Command(Kind.STITCH, -4, 6))
        self.assertEqual(stitched[0] & 0x1F, 0)
        self.assertEqual(stitched[1], 6)
        self.assertEqual(stitched[2], 4)

    def test_high_needles_do_not_end_the_file(self):
        # 0xF0 and 0xF7 are needles 8 and 15. Both have bit 0x10, which is also
        # the end flag, so they must not stop the reader.
        body = bytes((
            0x80, 0, 10,
            0xF0, 0, 0,
            0x80, 0, 10,
            0xF7, 0, 0,
            0x80, 0, 5,
            0xF8, 0, 0,
        ))
        loaded = _read_dsb_body(body)
        self.assertEqual(
            [(c.kind, c.needle) for c in loaded.commands],
            [
                (Kind.STITCH, None),
                (Kind.NEEDLE, 8),
                (Kind.STITCH, None),
                (Kind.NEEDLE, 15),
                (Kind.STITCH, None),
                (Kind.END, None),
            ],
        )
        self.assertEqual([c.dx for c in loaded.commands if c.kind is Kind.STITCH], [10, 10, 5])

    def test_chinese_color_change_move_is_drawn(self):
        # 0x88 is a Chinese color change. 0x8A is needle 2. Both carry a sewn move.
        body = bytes((
            0x88, 0, 40,
            0x8A, 0, 15,
            0xF8, 0, 0,
        ))
        loaded = _read_dsb_body(body)
        color, needle, end = loaded.commands
        self.assertEqual(color.kind, Kind.COLOR)
        self.assertTrue(color.sew)
        self.assertEqual((color.dx, color.dy), (40, 0))
        self.assertEqual((needle.kind, needle.needle, needle.sew), (Kind.NEEDLE, 2, True))
        self.assertEqual(end.kind, Kind.END)
        self.assertFalse(loaded.warnings)
        segments = _segments(loaded)
        self.assertEqual(segments, [(0.0, 0.0, 40.0, 0.0, 0), (40.0, 0.0, 55.0, 0.0, 1)])

    def test_negative_color_change_move_is_drawn(self):
        # Both sign bits turn 0x88 into 0xE8, and 0x8A (needle 2) into 0xEA.
        # Magnitudes are Y then X: 12 and 30, then 4 and 7.
        body = bytes((
            0xE8, 12, 30,
            0xEA, 4, 7,
            0xF8, 0, 0,
        ))
        loaded = _read_dsb_body(body)
        color, needle, end = loaded.commands
        self.assertEqual((color.kind, color.dx, color.dy, color.sew), (Kind.COLOR, -30, -12, True))
        self.assertEqual(
            (needle.kind, needle.needle, needle.dx, needle.dy, needle.sew),
            (Kind.NEEDLE, 2, -7, -4, True),
        )
        self.assertEqual(end.kind, Kind.END)
        from embroidery_render.dsb import _classify

        self.assertFalse(_classify(0xE8, 0, 0).sew)
        high = _classify(0xF0, -5, -6)
        self.assertEqual((high.kind, high.needle, high.sew), (Kind.NEEDLE, 8, True))
        segments = _segments(loaded)
        self.assertEqual(
            segments,
            [(0.0, 0.0, -30.0, -12.0, 0), (-30.0, -12.0, -37.0, -16.0, 1)],
        )

    def test_bounds_include_the_start_of_a_stitch(self):
        pattern = Pattern(
            commands=[
                Command(Kind.JUMP, 0, 500),
                Command(Kind.STITCH, -80, -500),
                Command(Kind.END),
            ]
        )
        self.assertEqual(pattern.stitch_bounds(), (-80, 0, 0, 500))
        origin_x, origin_y, _scale, _width, _height = _frame(pattern, 400)
        self.assertLessEqual(origin_x, -8.0)
        self.assertGreaterEqual(origin_y, 50.0)


class FabricTests(unittest.TestCase):
    def test_chinese_twill(self):
        fabric, threads = parse_fabric("米白色棉斜纹，细腻")
        self.assertEqual(fabric.color_name, "米白")
        self.assertEqual(fabric.material, "cotton")
        self.assertEqual(fabric.weave, "twill")
        self.assertLess(fabric.yarn_mm, 0.22)
        self.assertIsNone(threads)

    def test_denim_and_silk(self):
        denim, _ = parse_fabric("深蓝色牛仔")
        self.assertEqual(denim.weave, "denim")
        self.assertLess(denim.color[2], 140)
        silk, _ = parse_fabric("黑色真丝缎")
        self.assertEqual(silk.material, "silk")
        self.assertEqual(silk.weave, "satin")
        self.assertLess(silk.color[0], 40)

    def test_thread_clause_does_not_recolor_cloth(self):
        fabric, threads = parse_fabric("白棉布，绣线先用深绿，再用正红，最后金色")
        self.assertEqual(fabric.color_name, "白")
        self.assertEqual([name for name in _names(threads)], ["深绿", "正红", "金色"])

    def test_english(self):
        fabric, _ = parse_fabric("navy cotton twill")
        self.assertEqual(fabric.material, "cotton")
        self.assertEqual(fabric.weave, "twill")
        self.assertEqual(fabric.color_name, "navy")

    def test_leather_without_color_is_not_called_ivory(self):
        leather, _ = parse_fabric("皮革")
        self.assertEqual(leather.material, "leather")
        self.assertEqual(leather.color_name, "棕")
        self.assertTrue(any("棕" in note for note in leather.notes))
        self.assertFalse(any("米白" in note for note in leather.notes))
        cotton, _ = parse_fabric("棉布")
        self.assertTrue(any("米白" in note for note in cotton.notes))

    def test_viscose_linen_density_and_tcx(self):
        fabric, _ = parse_fabric("TCX 12-0304 黏胶亚麻 平布 密度 68*56/ 21s*12S")
        self.assertEqual(fabric.material, "viscose_linen")
        self.assertEqual(fabric.weave, "plain")
        self.assertEqual(fabric.color, (238, 233, 214))
        self.assertEqual(fabric.color_name, "tcx 12-0304")
        # 68×56 ends/inch → about 0.41 mm mean pitch, nudged by yarn counts.
        self.assertGreater(fabric.yarn_mm, 0.3)
        self.assertLess(fabric.yarn_mm, 0.5)
        self.assertGreater(fabric.irregularity, 0.15)


class RenderTests(unittest.TestCase):
    def test_red_stitch_on_white_is_redder_than_cloth(self):
        pattern = Pattern(
            name="LINE",
            commands=[
                Command(Kind.JUMP, -80, 0),
                Command(Kind.STITCH, 160, 0),
                Command(Kind.END),
            ],
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "line.png")
            info = render_pattern(pattern, "白色棉布", path, threads="#CC2030", size=360, seed=2)
            image = np.asarray(Image.open(path).convert("RGB"))
        self.assertEqual(info.stitches, 1)
        self.assertTrue(image.shape[0] > 100 and image.shape[1] > 100)
        redness = image[:, :, 0].astype(np.int16) - image[:, :, 1].astype(np.int16)
        self.assertGreater(int(redness.max()), 40)
        corner = image[:12, :12].mean()
        self.assertGreater(corner, 170)

    def test_black_cloth_is_darker_than_white(self):
        pattern = Pattern(name="EMPTY", commands=[Command(Kind.END)])
        with tempfile.TemporaryDirectory() as directory:
            black = os.path.join(directory, "black.png")
            white = os.path.join(directory, "white.png")
            render_pattern(pattern, "黑色棉布", black, size=180, seed=1)
            render_pattern(pattern, "白色棉布", white, size=180, seed=1)
            black_mean = np.asarray(Image.open(black).convert("L")).mean()
            white_mean = np.asarray(Image.open(white).convert("L")).mean()
        self.assertLess(black_mean, white_mean - 80)

    def test_matte_finish_has_no_satin_glint_and_ground_can_be_set(self):
        pattern = Pattern(
            name="LINE",
            commands=[
                Command(Kind.JUMP, -80, 0),
                Command(Kind.STITCH, 160, 0),
                Command(Kind.END),
            ],
        )
        with tempfile.TemporaryDirectory() as directory:
            satin_path = os.path.join(directory, "satin.png")
            matte_path = os.path.join(directory, "matte.png")
            render_pattern(pattern, "白色棉布", satin_path, threads="#CC2030", size=280, seed=2, finish="satin")
            render_pattern(
                pattern,
                "白色棉布",
                matte_path,
                threads="#CC2030",
                size=280,
                seed=2,
                finish="matte",
                ground=(20, 90, 40),
            )
            satin = np.asarray(Image.open(satin_path).convert("RGB"))
            matte = np.asarray(Image.open(matte_path).convert("RGB"))
        thread = satin[:, :, 0] > satin[:, :, 1] + 20
        self.assertGreater(int(thread.sum()), 10)
        # The satin streak lifts green and blue toward white. Matte thread stays red.
        self.assertGreater(int(satin[:, :, 1][thread].max()), int(matte[:, :, 1][thread].max()) + 8)
        corner = matte[:10, :10].mean(axis=(0, 1))
        self.assertGreater(corner[1], corner[0] + 15)

    def test_sample_preview_runs(self):
        pattern = camellia_pattern()
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "flower.png")
            info = render_pattern(
                pattern,
                "米白色棉斜纹，细腻",
                path,
                threads="#2F6B45,#A82434,#C6A15A",
                size=280,
                seed=1,
            )
            image = np.asarray(Image.open(path).convert("RGB"))
        self.assertGreater(info.stitches, 400)
        self.assertGreater(float(image.std()), 8.0)
        self.assertTrue(path.endswith(".png"))


def _read_dsb_body(body: bytes) -> Pattern:
    header = build_header(Pattern(name="NEEDLE", commands=[Command(Kind.END)]))
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "needles.dsb")
        with open(path, "wb") as handle:
            handle.write(header + body)
        return read_dsb(path)


def _names(threads):
    from embroidery_render.fabric import _iter_colors

    # The parser returns RGB; map the known sample sentence back through labels.
    labels = []
    for _prefix, rgb, label in _iter_colors("深绿正红金色"):
        if rgb in threads:
            labels.append(label)
    return labels


if __name__ == "__main__":
    unittest.main()
