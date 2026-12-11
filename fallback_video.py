import asyncio
import subprocess
from pathlib import Path
import edge_tts
from schemas import ContentAssetPack


async def _synthesize_voice(text: str, mp3_path: Path, voice: str = "en-US-AndrewNeural"):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(mp3_path))


def build_faceless_slide_reel(pack: ContentAssetPack, paths: dict) -> str:
    out_dir = Path(paths["folder"])
    ig_dir = Path(paths["ig_slides_dir"])
    narration_text = " ".join([seg.spoken_line for seg in pack.video_script_segments])

    audio_path = out_dir / "06_fallback_voiceover.mp3"
    video_path = out_dir / "06_fallback_reel.mp4"

    asyncio.run(_synthesize_voice(narration_text, audio_path))

    slides = sorted(ig_dir.glob("slide_*.jpg")) or sorted(ig_dir.glob("slide_*.png"))
    if not slides:
        raise FileNotFoundError(f"No slide images found in {ig_dir}")

    concat_file = out_dir / "slides_concat.txt"
    with concat_file.open("w", encoding="utf-8") as f:
        for s in slides:
            f.write(f"file '{s.resolve().as_posix()}'\n")
            f.write("duration 6\n")
        f.write(f"file '{slides[-1].resolve().as_posix()}'\n")

    cmd = [
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-i", str(audio_path),
        "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=#0B1120,fps=30",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-shortest",
        str(video_path),
    ]
    subprocess.run(cmd, check=True)
    concat_file.unlink(missing_ok=True)
    print(f"[Fallback Video] Built faceless Reel: {video_path}")
    return str(video_path)
