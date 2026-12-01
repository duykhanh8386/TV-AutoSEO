"""Regression tests for mux_audio_into_video overlay handling."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.utils import get_video_duration, mux_audio_into_video


class MuxOverlayCommandTests(unittest.TestCase):
    def test_overlay_compress_command_avoids_infinite_loop(self):
        with tempfile.TemporaryDirectory() as directory:
            png = Path(directory) / "overlay.png"
            png.write_bytes(b"fake-png")
            with (
                patch("src.utils.run_owned_process") as run,
                patch("src.utils.has_working_h264_qsv", return_value=False),
            ):
                mux_audio_into_video(
                    "clip.mp4", "music.mp3", "out.mp4", duration=20,
                    overlay_png=str(png),
                )
            compress_cmd = run.call_args_list[0].args[0]
            self.assertNotIn("-loop", compress_cmd)
            self.assertNotIn("-shortest", compress_cmd)
            self.assertIn(str(png), compress_cmd)
            filter_expr = compress_cmd[compress_cmd.index("-filter_complex") + 1]
            self.assertIn("overlay=0:0:eof_action=repeat[outv]", filter_expr)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
class MuxOverlayRealFfmpegTests(unittest.TestCase):
    @staticmethod
    def media(*args):
        return subprocess.run(list(args), check=True, capture_output=True)

    def test_overlay_png_finishes_cleanly_and_blends_across_full_video(self):
        with tempfile.TemporaryDirectory(prefix="tva-overlay-test-") as directory:
            folder = Path(directory)
            video, audio = folder / "video.mp4", folder / "music.mp3"
            png, output = folder / "overlay.png", folder / "out.mp4"
            self.media(
                "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "color=c=blue:s=640x360:r=24:d=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video),
            )
            self.media(
                "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=5",
                "-c:a", "libmp3lame", str(audio),
            )
            self.media(
                "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "color=c=red@0.5:s=320x180,format=rgba",
                "-frames:v", "1", str(png),
            )
            with patch("src.utils.has_working_h264_qsv", return_value=False):
                mux_audio_into_video(
                    str(video), str(audio), str(output),
                    duration=5.0, overlay_png=str(png), loop_transition=False,
                )
            info = json.loads(
                self.media(
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height", "-of", "json", str(output),
                ).stdout
            )["streams"][0]
            self.assertEqual((info["width"], info["height"]), (640, 360))
            self.assertAlmostEqual(get_video_duration(output), 5.0, delta=0.2)
            raw = self.media(
                "ffmpeg", "-v", "error", "-i", str(output), "-an",
                "-vf", "scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
            ).stdout
            frames = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
            self.assertGreater(len(frames), 100)
            for idx in (0, len(frames) - 1):
                r, _g, b = frames[idx]
                self.assertGreater(r, 60, (idx, frames[idx]))
                self.assertGreater(b, 60, (idx, frames[idx]))


if __name__ == "__main__":
    unittest.main()
