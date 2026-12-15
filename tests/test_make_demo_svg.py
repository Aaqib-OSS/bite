"""The demo SVG generator runs on every Python Bite supports (3.10 can't read a backslash inside an f-string)."""
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "assets" / "make_demo_svg.py"


def test_the_demo_svg_generator_runs_and_marks_bold_text(tmp_path):
    out = tmp_path / "demo.svg"
    subprocess.run([sys.executable, str(SCRIPT), str(out)], check=True, capture_output=True, text=True)
    svg = out.read_text(encoding="utf-8")
    assert svg.lstrip().startswith("<svg")
    assert '<tspan fill="' in svg
    assert ' font-weight="bold">' in svg


def test_the_phone_clips_show_text_at_12_px_or_more(tmp_path):
    # README shows the clips about 358 px wide on a phone; the 860-wide clips drew 14 px text at under 6 px there
    # (CH 12-11: "no one should have to squint"). The phone versions wrap so the same text shows at 12 px or more.
    import re
    root = SCRIPT.parent
    for script in ("make_catch_svg.py", "make_demo_svg.py"):
        out = tmp_path / (script + ".svg")
        subprocess.run([sys.executable, str(root / script), str(out), "--phone"], check=True, capture_output=True)
        svg = out.read_text(encoding="utf-8")
        width = float(re.search(r'viewBox="0 0 ([\d.]+)', svg).group(1))
        assert 14 * 358 / width >= 12, f"{script}: 14 px text shows at {14 * 358 / width:.1f} px"
        for line in re.findall(r'<text x="18"[^>]*xml:space="preserve">(.*?)<animate', svg):
            plain = re.sub(r"<[^>]+>", "", line).replace("&quot;", '"').replace("&#x27;", "'").replace("&amp;", "&")
            assert len(plain) <= 44, f"{script}: line too long for a phone: {plain!r}"
    # the committed phone clips are the generator's output
    for name, script in (("bite-catch-phone.svg", "make_catch_svg.py"), ("bite-demo-phone.svg", "make_demo_svg.py")):
        out = tmp_path / name
        subprocess.run([sys.executable, str(root / script), str(out), "--phone"], check=True, capture_output=True)
        # (a Windows checkout may turn the committed file's line ends into CRLF)
        assert out.read_text(encoding="utf-8") == (root / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_both_clips_use_the_shared_theme_and_its_readable_colors(tmp_path):
    # CH 12-15: every picture on his repos shares one look (.github/theme.py, copied from connabyss/connabyss)
    import re
    sys.path.insert(0, str(SCRIPT.parent.parent / ".github"))
    import theme
    for script in ("make_catch_svg.py", "make_demo_svg.py"):
        out = tmp_path / (script + ".svg")
        subprocess.run([sys.executable, str(SCRIPT.parent / script), str(out)], check=True, capture_output=True)
        svg = out.read_text(encoding="utf-8")
        assert f'fill="{theme.GROUND}"' in svg and "#0d1117" not in svg
        for color in set(re.findall(r'<(?:text|tspan)[^>]*fill="(#[0-9a-f]{6})"', svg)):
            assert theme.contrast(color) >= 4.5, (script, color)
