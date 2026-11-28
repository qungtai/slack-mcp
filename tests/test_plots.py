import json
import os
import struct
import tempfile
import unittest
from unittest import mock

import pytest
from fixtures import northwind_plots

from slack_mcp.tools import plots

CATS = ["Th1", "Th2", "Th3"]
SERIES = [{"name": "A", "values": [1, 2, 3]}, {"name": "B", "values": [3, 2, 1]}]


def write_png(path):
    with open(path, "wb") as f:
        f.write(b"png")


def spec(kind, **kw):
    base = {
        "stacked_bar": {"categories": CATS, "series": SERIES},
        "stacked_area": {"categories": CATS, "series": SERIES},
        "waterfall": {"steps": [{"label": "Base", "value": 10, "kind": "start"}, {"label": "X", "value": 5}, {"label": "Y", "value": -2}, {"label": "Total", "kind": "total"}]},
        "scatter": {"points": [{"label": "a", "x": 1, "y": 2}, {"label": "b", "x": 2, "y": 3}]},
        "heatmap": {"rows": ["r1", "r2"], "columns": ["c1", "c2", "c3"], "values": [[1, 2, 3], [4, None, 6]]},
        "small_multiples": {"categories": CATS, "series": SERIES},
        "response_curve": {"x": [0, 1, 2], "lines": [{"name": "A", "y": [0, 5, 8], "lower": [0, 4, 6], "upper": [0, 6, 10]}], "current_x": 1},
    }[kind]
    return {"type": kind, "title": "T", **base, **kw}


class ValidationTest(unittest.TestCase):
    def bad(self, kind, fragment, **kw):
        with self.assertRaisesRegex(ValueError, fragment):
            plots.validate_spec(spec(kind, **kw))

    def test_every_type_accepts_a_minimal_spec(self):
        for kind in plots.PLOT_TYPES:
            out = plots.validate_spec(spec(kind))
            self.assertEqual(out["type"], kind)
            json.dumps(out)

    def test_unknown_type_and_title(self):
        with self.assertRaisesRegex(ValueError, "type must be"):
            plots.validate_spec({"type": "pie", "title": "x"})
        with self.assertRaisesRegex(ValueError, "title"):
            plots.validate_spec({**spec("stacked_bar"), "title": ""})
        self.bad("stacked_bar", "title is", title="x" * 121)

    def test_stacked_rules(self):
        self.bad("stacked_bar", "expected 3", series=[{"name": "A", "values": [1, 2]}])
        self.bad("stacked_bar", "negative", series=[{"name": "A", "values": [1, -2, 3]}])
        self.bad("stacked_bar", "unique", series=[SERIES[0], SERIES[0]])
        self.bad("stacked_bar", "at most 8|max 8", series=[{"name": str(i), "values": [1, 2, 3]} for i in range(9)])
        self.bad("stacked_bar", "mode", mode="stacked")
        self.bad("stacked_bar", "non-zero total", mode="percent", series=[{"name": "A", "values": [0, 1, 1]}])
        self.bad("stacked_area", "at least 2", categories=["a"], series=[{"name": "A", "values": [1]}])
        self.bad("stacked_bar", "numbers", series=[{"name": "A", "values": [1, "x", 3]}])
        self.bad("stacked_bar", "numbers", series=[{"name": "A", "values": [1, True, 3]}])

    def test_waterfall_rules(self):
        self.bad("waterfall", "running sum", steps=[{"label": "B", "value": 10}, {"label": "X", "value": 5}, {"label": "T", "kind": "total", "value": 99}])
        self.bad("waterfall", "first step", steps=[{"label": "T", "kind": "total"}, {"label": "X", "value": 1}])
        self.bad("waterfall", "only the first", steps=[{"label": "B", "value": 1, "kind": "start"}, {"label": "C", "value": 1, "kind": "start"}])
        self.bad("waterfall", "numeric value", steps=[{"label": "B", "value": 1}, {"label": "X"}])
        self.bad("waterfall", "kind must", steps=[{"label": "B", "value": 1}, {"label": "X", "value": 1, "kind": "up"}])
        self.bad("waterfall", "legend", legend={"bogus": "x"})
        ok = plots.validate_spec(spec("waterfall", steps=[{"label": "B", "value": 10}, {"label": "X", "value": 5}, {"label": "T", "kind": "total", "value": 15}]))
        self.assertEqual(ok["steps"][0]["kind"], "start")

    def test_scatter_rules(self):
        pts = [{"label": "a", "x": 1, "y": 1, "group": g} for g in "abcd"]
        self.bad("scatter", "at most 3 groups", points=pts)
        self.bad("scatter", "every point a size", points=[{"label": "a", "x": 1, "y": 1, "size": 3}, {"label": "b", "x": 2, "y": 2}])
        self.bad("scatter", "every point a group", points=[{"label": "a", "x": 1, "y": 1, "group": "g"}, {"label": "b", "x": 2, "y": 2}])
        self.bad("scatter", "numeric x", points=[{"label": "a", "x": "one", "y": 1}, {"label": "b", "x": 2, "y": 2}])
        self.bad("scatter", "size", points=[{"label": "a", "x": 1, "y": 1, "size": -1}, {"label": "b", "x": 2, "y": 2, "size": 1}])
        self.bad("scatter", "y_ref", y_ref={"label": "x"})

    def test_heatmap_rules(self):
        self.bad("heatmap", "expected 3", values=[[1, 2], [3, 4]])
        self.bad("heatmap", "at least 2", values=[[1, 2, 3]])
        self.bad("heatmap", "no numbers", values=[[None] * 3, [None] * 3])

    def test_small_multiples_and_curve_rules(self):
        self.bad("small_multiples", "at least 2", series=[SERIES[0]])
        self.bad("small_multiples", "panel_columns", panel_columns=9)
        self.bad("response_curve", "increasing", x=[0, 2, 1])
        self.bad("response_curve", "expected 3", lines=[{"name": "A", "y": [1, 2]}])
        self.bad("response_curve", "both lower and upper", lines=[{"name": "A", "y": [1, 2, 3], "lower": [0, 1, 2]}])
        self.bad("response_curve", "exceeds upper", lines=[{"name": "A", "y": [1, 2, 3], "lower": [5, 5, 5], "upper": [1, 1, 1]}])
        self.bad("response_curve", "within the x range", current_x=5)
        self.bad("response_curve", "x_labels", x_labels=["a"])

    def test_numeric_strings_are_accepted_everywhere_a_number_goes(self):
        heat = plots.validate_spec(spec("heatmap", values=[["1", "2.5", "-3"], ["4", None, "1e3"]]))
        self.assertEqual(heat["values"], [[1, 2.5, -3], [4, None, 1000.0]])
        self.assertIsInstance(heat["values"][0][0], int)
        bar = plots.validate_spec(spec("stacked_bar", series=[{"name": "A", "values": ["1", "2", " 3 "]}]))
        self.assertEqual(bar["series"][0]["values"], [1, 2, 3])
        wf = plots.validate_spec(spec("waterfall", steps=[{"label": "B", "value": "10"}, {"label": "X", "value": "5"}, {"label": "T", "kind": "total", "value": "15"}]))
        self.assertEqual([s["value"] for s in wf["steps"]], [10, 5, 15])
        sc = plots.validate_spec(spec("scatter", points=[{"label": "a", "x": "1", "y": "2.5", "size": "3"}, {"label": "b", "x": 2, "y": 3, "size": 1}],
                                      y_ref={"value": "1"}))
        self.assertEqual((sc["points"][0]["x"], sc["points"][0]["y"], sc["points"][0]["size"], sc["y_ref"]["value"]), (1, 2.5, 3, 1))
        curve = plots.validate_spec(spec("response_curve", x=["0", "1", "2"], current_x="1",
                                         lines=[{"name": "A", "y": ["0", "5", "8"], "lower": ["0", "4", "6"], "upper": ["0", "6", "10"], "current_x": "1"}]))
        self.assertEqual((curve["x"], curve["current_x"], curve["lines"][0]["y"]), ([0, 1, 2], 1, [0, 5, 8]))

    def test_non_numeric_strings_and_special_values_are_still_rejected(self):
        self.bad("heatmap", "got 'abc'", values=[["abc", 2, 3], [4, 5, 6]])
        self.bad("heatmap", "got nan", values=[["nan", 2, 3], [4, 5, 6]])
        self.bad("heatmap", "got inf", values=[["inf", 2, 3], [4, 5, 6]])
        self.bad("heatmap", "got ''", values=[["", 2, 3], [4, 5, 6]])
        self.bad("scatter", "numeric x", points=[{"label": "a", "x": "one", "y": 1}, {"label": "b", "x": 2, "y": 2}])

    def test_common_fields(self):
        self.bad("stacked_bar", "decimals", decimals=9)
        out = plots.validate_spec(spec("stacked_bar", subtitle="s", source="src", prefix="$", decimals=1))
        self.assertEqual((out["subtitle"], out["source"], out["prefix"], out["decimals"]), ("s", "src", "$", 1))


class PostPlotTest(unittest.TestCase):
    def test_needs_destination(self):
        with self.assertRaisesRegex(ValueError, "channel_id"):
            plots.post_plot(**spec("stacked_bar"))

    def test_invalid_spec_never_renders_or_posts(self):
        with mock.patch.object(plots, "render") as render, mock.patch.object(plots, "post_image") as post:
            with self.assertRaises(ValueError):
                plots.post_plot(channel_id="C1", **spec("stacked_bar", series=[]))
        render.assert_not_called()
        post.assert_not_called()

    def test_renders_then_posts_with_alt_text(self):
        seen = {}

        def fake_render(clean, path):
            seen["spec"] = clean
            write_png(path)
            return {"font": "Arial", "type": clean["type"]}

        with mock.patch.object(plots, "render", fake_render), mock.patch.object(plots, "post_image", return_value={"channel": "C1", "ts": "1.2", "file_id": "F1"}) as post:
            out = plots.post_plot(channel_id="C1", thread_ts="9.9", text="intro", **spec("waterfall", subtitle="sub"))
        args, kwargs = post.call_args
        self.assertEqual(args[0], "C1")
        self.assertTrue(args[1].endswith("waterfall.png"))
        self.assertEqual(kwargs["alt_text"], "waterfall: T. sub")
        self.assertEqual((kwargs["text"], kwargs["thread_ts"]), ("intro", "9.9"))
        self.assertEqual(out["ts"], "1.2")
        self.assertEqual(seen["spec"]["type"], "waterfall")

    def test_save_to_only_renders(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "x.png")

            def fake_render(clean, path):
                write_png(path)
                return {"font": "Arial"}

            with mock.patch.object(plots, "render", fake_render), mock.patch.object(plots, "post_image") as post:
                out = plots.post_plot(save_to=target, **spec("heatmap"))
            post.assert_not_called()
            self.assertEqual(out["path"], target)
            self.assertTrue(os.path.exists(target))
            with self.assertRaisesRegex(ValueError, r"\.png"):
                plots.post_plot(save_to=os.path.join(tmp, "x.jpg"), **spec("heatmap"))

    def test_render_reports_renderer_errors(self):
        done = mock.Mock(returncode=1, stdout="", stderr="Traceback ... boom")
        with mock.patch.object(plots, "renderer_command", return_value=["python"]), mock.patch.object(plots.subprocess, "run", return_value=done):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                plots.render({"type": "heatmap"}, "x.png")

    def test_schema_advertises_numbers_not_strings(self):
        props = plots.TOOLS["slack_post_plot"][2]["properties"]
        self.assertEqual(props["values"]["items"], {"type": "array", "items": {"type": ["number", "null"]}})
        self.assertEqual(props["series"]["items"]["properties"]["values"]["items"], {"type": "number"})
        self.assertEqual(props["x"]["items"], {"type": "number"})
        self.assertEqual(props["steps"]["items"]["properties"]["value"], {"type": "number"})
        self.assertEqual({k: props["points"]["items"]["properties"][k]["type"] for k in ("x", "y", "size")}, {"x": "number", "y": "number", "size": "number"})
        self.assertEqual(props["x_ref"]["properties"]["value"], {"type": "number"})
        line = props["lines"]["items"]["properties"]
        self.assertEqual((line["y"], line["lower"], line["upper"], line["current_x"]), (plots._NUMS, plots._NUMS, plots._NUMS, {"type": "number"}))

    def test_contract(self):
        self.assertEqual(set(plots.TOOLS), {"slack_post_plot"})
        fn, desc, sch = plots.TOOLS["slack_post_plot"]
        self.assertEqual(sch["required"], ["type", "title"])
        self.assertEqual(sch["properties"]["type"]["enum"], list(plots.PLOT_TYPES))
        for kind in plots.PLOT_TYPES:
            self.assertIn(kind, desc)
        self.assertFalse(plots.READ_ONLY & plots.DESTRUCTIVE)


class RendererCommandTest(unittest.TestCase):
    def test_prefers_the_current_interpreter_when_matplotlib_is_importable(self):
        with mock.patch.object(plots.importlib.util, "find_spec", return_value=object()), mock.patch.object(plots.shutil, "which", return_value="/bin/uv"):
            cmd = plots.renderer_command("/t/render_plot.py")
        self.assertEqual(cmd, [plots.sys.executable, "-I", "/t/render_plot.py"])

    def test_falls_back_to_uv_running_the_inline_dependencies(self):
        with mock.patch.object(plots.importlib.util, "find_spec", side_effect=[object(), None]), mock.patch.object(plots.shutil, "which", return_value="/bin/uv"):
            cmd = plots.renderer_command("/t/render_plot.py")
        self.assertEqual(cmd, ["/bin/uv", "run", "--quiet", "--no-project", "--script", "/t/render_plot.py"])

    def test_names_both_ways_out_when_nothing_is_available(self):
        with mock.patch.object(plots.importlib.util, "find_spec", return_value=None), mock.patch.object(plots.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, r"slack-user-mcp\[plots\].*install uv"):
                plots.renderer_command("/t/render_plot.py")

    def test_the_renderer_runs_from_a_copy_outside_the_package(self):
        seen = {}

        def fake_run(cmd, **_kw):
            seen["script"] = cmd[-3]
            return mock.Mock(returncode=0, stdout='{"font": "Arial", "type": "heatmap"}\n', stderr="")

        def fake_command(script):
            self.assertTrue(os.path.isfile(script))
            return ["python", script]

        with mock.patch.object(plots, "renderer_command", fake_command), mock.patch.object(plots.subprocess, "run", fake_run):
            plots.render({"type": "heatmap"}, "x.png")
        self.assertNotEqual(os.path.dirname(seen["script"]), os.path.dirname(plots.RENDERER))
        self.assertEqual(os.path.basename(seen["script"]), "render_plot.py")

    def test_renderer_file_ships_inside_the_package(self):
        self.assertTrue(os.path.isfile(plots.RENDERER))
        self.assertEqual(os.path.basename(os.path.dirname(plots.RENDERER)), "slack_mcp")


class ShowcaseTest(unittest.TestCase):
    def test_every_type_has_a_valid_showcase_built_from_the_fixtures(self):
        shown = northwind_plots.showcases()
        self.assertEqual({s["type"] for _l, _c, s in shown}, set(plots.PLOT_TYPES))
        for label, _context, spec in shown:
            with self.subTest(label):
                self.assertEqual(plots.validate_spec(spec)["title"], spec["title"])

    def test_waterfall_legend_is_english_unless_localised(self):
        by_label = {label: spec for label, _c, spec in northwind_plots.showcases()}
        self.assertNotIn("legend", plots.validate_spec(by_label["waterfall"]))
        self.assertEqual(plots.validate_spec(by_label["waterfall vi"])["legend"], {"total": "Nền / Tổng", "up": "Đóng góp kênh"})


def _renderer_available():
    try:
        plots.renderer_command("render_plot.py")
    except RuntimeError:
        return False
    return True


@unittest.skipUnless(_renderer_available(), "needs matplotlib and numpy, or uv")
class RenderSmokeTest(unittest.TestCase):
    """Runs the real renderer on the synthetic fixtures."""

    def test_each_showcase_renders_1600x900_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            for label, _context, spec in northwind_plots.showcases():
                path = os.path.join(tmp, f"{label.replace(' ', '_')}.png")
                info = plots.render(plots.validate_spec(spec), path)
                with open(path, "rb") as f:
                    head = f.read(24)
                self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n", label)
                self.assertEqual(struct.unpack(">II", head[16:24]), (1600, 900), label)
                self.assertIn(info["font"], ("Inter", "Segoe UI", "Arial", "Helvetica Neue", "Noto Sans", "DejaVu Sans"))
                self.assertLess(os.path.getsize(path), 2_000_000, label)

    def test_the_chosen_font_covers_every_vietnamese_glyph(self):
        pytest.importorskip("matplotlib")
        from matplotlib import font_manager

        from slack_mcp import render_plot

        face = font_manager.get_font(font_manager.findfont(font_manager.FontProperties(family=render_plot.pick_font())))
        missing = [c for c in render_plot.VIET_SAMPLE if c != " " and not face.get_char_index(ord(c))]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
