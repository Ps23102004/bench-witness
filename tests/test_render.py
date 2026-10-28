import json
import subprocess

from PIL import Image

from bw.render import color, draw_frame, parse_boxes, probe, render_overlay

WIRE_A = (
    "<0f>3<|box;x1=4;y1=4;x2=20;y2=20;w=64;h=48;c=0.96|><|mask;x=0;y=0;data=1,1,~00|>,"
    "17<|box;x1=30;y1=10;x2=40;y2=30;w=64;h=48|><|mask;x=0;y=0;data=1,1,~00|>\n"
    "<5f>3<|box;x1=6;y1=6;x2=22;y2=22;w=64;h=48|>\n"
)
WIRE_B = "<2f>9<|box;x1=0;y1=0;x2=10;y2=10;w=64;h=48;c=0.5|>\n<40f>9<|box;x1=1;y1=1;x2=11;y2=11;w=64;h=48|>\n"


def test_parse_boxes_sparse_ids_optional_c():
    b = parse_boxes(WIRE_A)
    assert sorted(b) == [0, 5]
    assert [x["id"] for x in b[0]] == [3, 17]
    assert b[0][0]["c"] == 0.96 and "c" not in b[0][1]
    assert b[5][0]["x2"] == 22 and b[5][0]["w"] == 64


def ffprobe(path, entry):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                        "-show_entries", f"stream={entry}", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def test_render_overlay(tmp_path):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=2",
                    "-pix_fmt", "yuv420p", str(video)], check=True)
    sam = tmp_path / "sam"
    sam.mkdir()
    (sam / "red tube.txt").write_text(WIRE_A)
    (sam / "dropper.txt").write_text(WIRE_B)
    events = tmp_path / "events.json"
    events.write_text(json.dumps([{"t_start_s": 0.5, "t_end_s": 0.8, "kind": "OVER",
                                   "object": "dropper", "target": "red tube"}]))
    out = tmp_path / "out" / "overlay.mp4"
    render_overlay(video, sam, events, out)
    assert out.exists()
    assert ffprobe(out, "nb_read_frames") == 20
    assert ffprobe(out, "width") == 32


def test_parse_boxes_header_fields_and_unknown_keys():
    b = parse_boxes("<3f;k=v>1<|box;x1=1;y1=2;x2=3;y2=4;junk;z=abc;w=8;h=8|>\n")
    assert list(b) == [3] and b[3][0]["x2"] == 3 and "z" not in b[3][0]


def test_draw_frame_inclusive_corner():
    img = Image.new("RGB", (32, 80), "black")
    box = {"id": 1, "x1": 4, "y1": 4, "x2": 40, "y2": 70, "w": 64, "h": 160}
    draw_frame(img, 0, 10, {"a": {0: [box]}}, [], 1.0, (64, 160))
    col = Image.new("RGB", (1, 1), color("a")).getpixel((0, 0))
    assert img.getpixel((20, 30)) == col      # right edge at (x2+1)*0.5 = 20.5
    assert img.getpixel((23, 30)) == (0, 0, 0)  # outside


def test_render_vfr_maps_frames_by_time(tmp_path):
    """Frames are resampled by timestamp (frame n = t n/fps), not counted: a VFR clip keeps its duration."""
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=3",
                    "-vf", "select=not(mod(n\\,3))", "-fps_mode", "vfr", "-pix_fmt", "yuv420p",
                    str(video)], check=True)
    assert ffprobe(video, "nb_read_frames") == 10
    sam = tmp_path / "sam"
    sam.mkdir()
    events = tmp_path / "events.json"
    events.write_text("[]")
    out = tmp_path / "o.mp4"
    render_overlay(video, sam, events, out)
    _, _, fps, dur = probe(video)
    assert abs(ffprobe(out, "nb_read_frames") - dur * fps) <= 1


def test_draw_frame_maps_source_frame_to_sam_frame():
    """SAM ran at 10 fps on a 30 fps source: source frame 30 (t=1 s) must look up SAM frame 10."""
    from bw.render import draw_frame
    img = Image.new("RGB", (64, 160), "black")
    box = {"id": 1, "x1": 0, "y1": 0, "x2": 9, "y2": 9, "w": 64, "h": 160, "c": 0.9}
    draw_frame(img, 30, 30, {"a": {10: [box]}}, [], 2.0, (64, 160), sam_fps=10)
    assert img.getpixel((0, 0)) != (0, 0, 0)
