"""Compare decoded RGBA values inside a binary white lock mask. No image writes."""
import argparse
import json
import sys
import warnings


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def compare(original, result, mask, tolerance=0):
    if not isinstance(tolerance, int) or not 0 <= tolerance <= 255:
        raise ValueError("tolerance must be an integer from 0 to 255")
    import numpy as np
    from PIL import Image, ImageOps

    def load(path, label):
        with Image.open(path) as im:
            if getattr(im, "n_frames", 1) != 1:
                raise ValueError(f"{label} must be a single still image")
            if im.mode not in {"1", "L", "LA", "P", "RGB", "RGBA"}:
                raise ValueError(f"{label} has unsupported mode {im.mode}")
            return ImageOps.exif_transpose(im).convert("RGBA")

    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        before, after, lock = (load(p, k) for p, k in (
            (original, "original"), (result, "result"), (mask, "mask")))
    if before.size != after.size or before.size != lock.size:
        raise ValueError(f"size mismatch: original {before.size}, result {after.size}, mask {lock.size}")

    w, h = before.size
    total = different = over = worst = 0
    # Keep the difference buffer small even for large product photographs.
    for y in range(0, h, 128):
        box = (0, y, w, min(y + 128, h))
        m = np.asarray(lock.crop(box))
        white = np.all(m == 255, axis=2)
        black = (m[:, :, 3] == 255) & np.all(m[:, :, :3] == 0, axis=2)
        if not np.all(white | black):
            raise ValueError("mask must be opaque black and white only; white marks the locked region")
        count = int(white.sum())
        if not count:
            continue
        total += count
        a = np.asarray(before.crop(box))[white].astype(np.int16)
        b = np.asarray(after.crop(box))[white]
        delta = np.abs(a - b).max(axis=1)
        different += int(np.count_nonzero(delta))
        over += int(np.count_nonzero(delta > tolerance))
        worst = max(worst, int(delta.max()))
    if not total:
        raise ValueError("empty lock mask: no white pixels")
    return {
        "status": "pass" if over == 0 else "fail",
        "exact_match": different == 0,
        "width": w, "height": h,
        "locked_pixels": total,
        "different_pixels": different,
        "max_channel_delta": worst,
        "tolerance": tolerance,
        "over_tolerance_pixels": over,
    }


def main(argv=None):
    parser = Parser(description=__doc__)
    parser.add_argument("--original", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--mask", required=True, help="Same size; opaque white locks, black ignores")
    parser.add_argument("--tolerance", type=int, default=0, help="Allowed per-channel difference (0-255)")
    try:
        report = compare(**vars(parser.parse_args(argv)))
    except Exception as err:
        print(json.dumps({"status": "error", "error": str(err)}))
        return 2
    print(json.dumps(report))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
