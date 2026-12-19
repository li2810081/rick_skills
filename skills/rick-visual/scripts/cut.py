"""Frame-counted local rough cuts. See references/tools.md for the plan format."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(*args):
    proc = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.decode("utf8", "replace")[-1200:])
    return proc.stdout


def media(path, kind, count=False):
    if not path.is_file():
        raise ValueError(f"Missing local input {path}")
    args = ["-count_frames"] if count else []
    info = json.loads(run("ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                          *args, "-show_streams", "-show_format", "-of", "json", str(path)))
    streams = [s for s in info["streams"] if s["codec_type"] == kind
               and not s.get("disposition", {}).get("attached_pic")]
    if not streams:
        raise ValueError(f"No {kind} in {path}")
    stream = streams[0]
    seconds = float(stream.get("duration") or info["format"]["duration"])
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"Invalid duration in {path}")
    return stream, seconds


def number(x):
    if type(x) not in (int, float) or not math.isfinite(x) or x < 0:
        raise ValueError(f"Expected a nonnegative finite number, got {x!r}")
    return x


def fields(data, names):
    if not isinstance(data, dict) or set(data) - set(names.split()):
        raise ValueError(f"Expected only these fields: {names}")


def plan(src, variant):
    data = json.loads(src.read_text(encoding="utf-8-sig"))
    fields(data, "width height fps duration shots audio variants")
    w, h, fps = (data[key] for key in ("width", "height", "fps"))
    if not all(type(x) is int and x > 0 for x in (w, h, fps)) or w % 2 or h % 2:
        raise ValueError("Use even dimensions and a positive integer fps")
    change = data["variants"][variant] if variant else {}
    if variant:
        fields(change, "shot src in")
        if not all(change.get(k) for k in ("shot", "src")):
            raise ValueError("Variant requires a shot and replacement src")
    inputs, filters, tracks, shots = [], [], [], {}
    frames = 0

    def add_input(path, start, length):
        inputs.extend(["-protocol_whitelist", "file,pipe", "-ss", f"{start:.9f}",
                       "-t", f"{length:.9f}", "-i", str(path)])

    def sound(index, stream, length, gain, at):
        target = f"[a{len(tracks)}]"
        samples = round(48000 * at)
        filters.append(f"[{index}:{stream['index']}]asetpts=PTS-STARTPTS,aresample=48000,"
                       f"aformat=channel_layouts=stereo,atrim=duration={length:.9f},"
                       f"volume={number(gain)},adelay={samples}S:all=1{target}")
        tracks.append(target)

    for i, shot in enumerate(data["shots"]):
        fields(shot, "id src in out sound role evidence")
        key = shot["id"]
        if not isinstance(key, str) or not key.strip() or key in shots:
            raise ValueError("Each shot needs a unique string id")
        start = number(shot.get("in", 0))
        n = round((number(shot["out"]) - start) * fps)
        if n < 1:
            raise ValueError(f"{key}: less than one output frame")
        changed = key == change.get("shot")
        if changed:
            start = number(change.get("in", 0))
        path = (src.parent / (change["src"] if changed else shot["src"])).resolve()
        if (changed and path == (src.parent / shot["src"]).resolve()
                and start == shot.get("in", 0)):
            raise ValueError(f"{key}: unchanged replacement source and in point")
        video, seconds = media(path, "video")
        length = n / fps
        if start + length > seconds + 1e-5 or (not changed and shot["out"] > seconds + 1e-5):
            raise ValueError(f"{key}: source too short for requested frames")
        add_input(path, start, length)
        filters.append(f"[{i}:{video['index']}]setpts=PTS-STARTPTS,fps={fps}:round=near,"
                       f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                       f"setsar=1,format=yuv420p,tpad=stop_mode=clone:stop=1,"
                       f"trim=end_frame={n},setpts=N/({fps}*TB)[v{i}]")
        shots[key] = {"file": path.name, "in_s": start, "at_s": frames / fps, "frames": n}
        if number(shot.get("sound", 0)):
            audio, _ = media(path, "audio")
            sound(i, audio, length, shot["sound"], frames / fps)
        frames += n
    if not frames or (variant and change["shot"] not in shots):
        raise ValueError("Missing shots or unknown variant target")
    total = frames / fps
    if "duration" in data and abs(number(data["duration"]) - total) > .5 / fps:
        raise ValueError(f"Expected {data['duration']} seconds, got {total}")
    filters.append("".join(f"[v{i}]" for i in range(len(shots))) +
                   f"concat=n={len(shots)}:v=1:a=0,setpts=N/({fps}*TB)[v]")
    for i, track in enumerate(data.get("audio", []), len(shots)):
        fields(track, "src shot offset in gain duration")
        path = (src.parent / track["src"]).resolve()
        stream, seconds = media(path, "audio")
        at = shots[track["shot"]]["at_s"] + number(track.get("offset", 0))
        start = number(track.get("in", 0))
        length = number(track.get("duration", seconds - start))
        if length <= 0 or start + length > seconds + 1e-5 or at + length > total + 1e-5:
            raise ValueError("Audio exceeds its source or the cut. Choose an explicit duration")
        add_input(path, start, length)
        sound(i, stream, length, track.get("gain", 1), at)
    maps = ["-map", "[v]"]
    if tracks:
        filters.append("".join(tracks) + f"amix=inputs={len(tracks)}:normalize=0,"
                       f"alimiter=limit=0.95:latency=1,apad,atrim=duration={total:.9f}[a]")
        maps.extend(["-map", "[a]", "-c:a", "aac", "-b:a", "192k"])
    args = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", *inputs, "-filter_complex",
            ";".join(filters), *maps, "-c:v", "libx264", "-crf", "18", "-preset", "fast",
            "-movflags", "+faststart"]
    cuts = ",".join(f"{s['at_s']:.8f}" for s in list(shots.values())[1:])
    return args, dict(shots=shots, variant=variant, frames=frames, duration_s=total,
                      audio_inputs=len(tracks), cuts=cuts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--variant")
    parser.add_argument("--out", type=Path, help="new MP4 path, omit to check without encoding")
    opts = parser.parse_args()
    try:
        args, info = plan(opts.plan, opts.variant)
        out = opts.out
        if out:
            if out.suffix.lower() != ".mp4" or out.exists():
                raise ValueError("Choose a new .mp4 path")
            out.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=out.parent) as td:
                tmp = Path(td) / "cut.mp4"
                run(*args, str(tmp))
                video, seconds = media(tmp, "video", count=True)
                if int(video["nb_read_frames"]) != info["frames"] or abs(seconds - info["duration_s"]) > .001:
                    raise ValueError("Output duration or frame count mismatch")
                if info["audio_inputs"] and abs(media(tmp, "audio")[1] - seconds) > .05:
                    raise ValueError("Output audio duration mismatch")
                # Both operations fail if a concurrent writer claimed the target.
                if os.name == "nt":
                    tmp.rename(out)
                else:
                    out.hardlink_to(tmp)
        print(json.dumps(info, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
