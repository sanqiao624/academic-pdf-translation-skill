"""Local Windows OCR with coordinates mapped back to the original PDF."""
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf


def original_rect(page):
    return page.rect * page.derotation_matrix


def read_region(page, rect, language):
    if os.name != "nt":
        raise RuntimeError("The bundled OCR backend requires Windows")
    visible = rect * page.rotation_matrix
    scale = min(3.5, 2300 / max(visible.width, visible.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=visible, alpha=False)
    with TemporaryDirectory(prefix="paper-ocr-") as work:
        path = Path(work) / "region.png"
        pix.save(path)
        worker = Path(__file__).with_name("windows_ocr.ps1")
        try:
            process = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(worker),
                 "-ImagePath", str(path), "-Language", language],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(str(error)) from error
    if process.returncode:
        detail = process.stderr.strip().splitlines()
        raise RuntimeError((detail[0] if detail else "Windows OCR failed")[:300])
    try:
        lines = json.loads(process.stdout)
    except ValueError as error:
        raise RuntimeError("Windows OCR returned invalid output") from error

    for line in lines:
        group, bounds = [], pymupdf.Rect()
        previous = None
        for word in line:
            x0, y0, x1, y1 = word["bbox"]
            box = pymupdf.Rect((x0 + pix.x) / scale, (y0 + pix.y) / scale,
                               (x1 + pix.x) / scale, (y1 + pix.y) / scale)
            if group and previous is not None and box.x0 - previous.x1 > max(22, box.height * 2.4):
                yield " ".join(group), (bounds * page.derotation_matrix) & rect
                group, bounds = [], pymupdf.Rect()
            group.append(word["text"])
            bounds |= box
            previous = box
        if group:
            yield " ".join(group), (bounds * page.derotation_matrix) & rect
