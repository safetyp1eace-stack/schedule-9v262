from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from .config import GROUP_NAME

logger = logging.getLogger("schedule.ocr")
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

# Match group like "9В-262" even if OCR confuses Cyrillic В with Latin B or drops dash
def _build_group_pattern(group_name: str) -> re.Pattern[str]:
    norm = group_name.upper().strip()
    parts = []
    for ch in norm:
        if ch in ("В", "B"):
            parts.append("[ВB8]")
        elif ch in ("С", "C"):
            parts.append("[СC]")
        elif ch in ("А", "A"):
            parts.append("[АA]")
        elif ch in ("Е", "E"):
            parts.append("[ЕE]")
        elif ch in ("К", "K"):
            parts.append("[КK]")
        elif ch in ("М", "M"):
            parts.append("[МM]")
        elif ch in ("Н", "H"):
            parts.append("[НH]")
        elif ch in ("О", "O"):
            parts.append("[ОO0]")
        elif ch in ("Р", "P"):
            parts.append("[РP]")
        elif ch in ("Т", "T"):
            parts.append("[ТT]")
        elif ch in ("Х", "X"):
            parts.append("[ХX]")
        elif ch in ("-", "–", "—"):
            parts.append(r"[-–—\s]*")
        else:
            parts.append(re.escape(ch))
    # Ensure exact match (do NOT match 9В-262к if looking for 9В-262, nor 9В-2621)
    return re.compile(r"(?<![0-9А-ЯA-Z])" + "".join(parts) + r"(?![0-9А-ЯA-ZкК])", re.IGNORECASE)


GROUP_REGEX = _build_group_pattern(GROUP_NAME)


def _has_tesseract() -> bool:
    if shutil.which("tesseract"):
        return True
    win_default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    return win_default.exists()


def _configure_pytesseract():
    import pytesseract

    if not shutil.which("tesseract"):
        win_default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if win_default.exists():
            pytesseract.pytesseract.tesseract_cmd = str(win_default)
    return pytesseract


def _ocr_batch_windows(pil_images: list[Image.Image], lang: str = "ru") -> list[str]:
    """Run Windows 10/11 built-in OCR (Windows.Media.Ocr) on a batch of cropped images in 1 PowerShell call."""
    if not pil_images:
        return []

    with tempfile.TemporaryDirectory(prefix="sched_ocr_") as tmpdir:
        tmp = Path(tmpdir)
        paths: list[str] = []
        for idx, im in enumerate(pil_images):
            p = tmp / f"cell_{idx:03d}.png"
            im.save(p, format="PNG")
            paths.append(str(p))

        list_file = tmp / "files.json"
        list_file.write_text(json.dumps(paths, ensure_ascii=False), encoding="utf-8")

        ps_script = r"""
param([string]$ListPath, [string]$LangTag)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]

$lang = [Windows.Globalization.Language]::new($LangTag)
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

$files = Get-Content -Raw -Encoding UTF8 $ListPath | ConvertFrom-Json
$results = @()
foreach ($path in $files) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocr = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $results += $ocr.Text
    $stream.Dispose()
}
$results | ConvertTo-Json -Compress
"""
        ps_file = tmp / "run_ocr.ps1"
        ps_file.write_text(ps_script, encoding="utf-8")

        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps_file),
                "-ListPath",
                str(list_file),
                "-LangTag",
                lang,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=45,
            check=True,
        )
        raw = proc.stdout.strip()
        if not raw:
            return [""] * len(pil_images)
        parsed = json.loads(raw)
        if isinstance(parsed, str):
            return [parsed]
        return [str(x or "") for x in parsed]


def _ocr_single_tesseract(im: Image.Image, psm: int = 6) -> str:
    pytesseract = _configure_pytesseract()
    cfg = f"--oem 3 --psm {psm}"
    return pytesseract.image_to_string(im, lang="rus+eng", config=cfg).strip()


def _ocr_column_strip_tesseract(
    img: Image.Image,
    x1: int,
    x2: int,
    ys: list[int],
    row_start: int = 1,
) -> dict[int, str]:
    """
    Fast 1-shot Tesseract OCR for an entire table column (e.g. 'группа' or 'гр.').
    Uses ONE tesseract process instead of spawning 50+ processes (critical for Render Free 0.1 CPU!).
    Returns {row_index: text}.
    """
    pytesseract = _configure_pytesseract()
    y_top = ys[row_start]
    y_bot = ys[-1]
    if y_bot <= y_top + 10 or x2 <= x1 + 6:
        return {}

    scale = 2
    crop = img.crop((x1 + 2, y_top, x2 - 2, y_bot)).convert("L")
    crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
    data = pytesseract.image_to_data(
        crop,
        lang="rus+eng",
        config="--oem 3 --psm 6",
        output_type=pytesseract.Output.DICT,
    )

    row_words: dict[int, list[str]] = {}
    n = len(data.get("text", []))
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        wy = int(data["top"][i]) + int(data["height"][i]) / 2.0
        orig_y = y_top + (wy / scale)
        # Map word center Y back to its exact grid row
        for r in range(row_start, len(ys) - 1):
            if ys[r] <= orig_y <= ys[r + 1]:
                row_words.setdefault(r, []).append(word)
                break

    return {r: " ".join(words) for r, words in row_words.items()}


def _ocr_batch_tesseract(pil_images: list[Image.Image], psm: int = 6) -> list[str]:
    return [_ocr_single_tesseract(im, psm=psm) for im in pil_images]


def ocr_images_batch(pil_images: list[Image.Image], psm: int = 6) -> list[str]:
    """Use Tesseract (Linux/Docker/Windows if installed) or Windows Native OCR fallback."""
    if not pil_images:
        return []
    if _has_tesseract():
        return _ocr_batch_tesseract(pil_images, psm=psm)
    if os.name == "nt":
        return _ocr_batch_windows(pil_images, lang="ru")
    raise RuntimeError("No local OCR engine available (install tesseract-ocr + tesseract-ocr-rus)")


def is_local_ocr_available() -> bool:
    return _has_tesseract() or os.name == "nt"


def _prep_cell(img: Image.Image, box: tuple[int, int, int, int], scale: int = 3, pad_in: int = 3) -> Image.Image:
    x1, y1, x2, y2 = box
    x1 = min(x2 - 2, x1 + pad_in)
    y1 = min(y2 - 2, y1 + pad_in)
    x2 = max(x1 + 2, x2 - pad_in)
    y2 = max(y1 + 2, y2 - pad_in)
    crop = img.crop((x1, y1, x2, y2)).convert("L")
    # High-contrast clean grayscale upscale + white border for accurate OCR
    if scale > 1:
        crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
    crop = ImageOps.expand(crop, border=16, fill=255)
    return crop


def _is_dash_or_empty(img: Image.Image, box: tuple[int, int, int, int]) -> bool:
    """Fast pixel check: detect empty cell or tiny single dash '-' without calling OCR."""
    x1, y1, x2, y2 = box
    crop = img.crop((x1 + 4, y1 + 3, max(x1 + 5, x2 - 4), max(y1 + 4, y2 - 3))).convert("L")
    arr = np.asarray(crop)
    dark = arr < 170
    ink_count = int(dark.sum())
    if ink_count < 10:
        return True
    ys, xs = np.where(dark)
    bh = int(ys.max() - ys.min() + 1)
    bw = int(xs.max() - xs.min() + 1)
    # A centered dash '-' has tiny height (<= 5px) and small width (<= 16px)
    if bh <= 5 and bw <= 18:
        return True
    return False


def _cluster_indices(indices: np.ndarray, max_gap: int = 4) -> list[int]:
    if len(indices) == 0:
        return []
    groups: list[list[int]] = [[int(indices[0])]]
    for val in indices[1:]:
        v = int(val)
        if v - groups[-1][-1] <= max_gap:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [int(round(sum(g) / len(g))) for g in groups]


def _find_table_blocks(gray: np.ndarray) -> list[dict[str, Any]]:
    """
    Detect crisp black-bordered table grids on white scanned/PDF sheets.
    Handles Windows PDF viewer chrome/margins and thin 1px slightly tilted borders.
    Returns list of table blocks: {x_lines: [...], y_lines: [...]} sorted left-to-right.
    """
    h, w = gray.shape

    # 1. Isolate the white document sheet (ignore dark/grey PDF viewer chrome & taskbar)
    pure_white = gray > 235
    xs_w = np.where(pure_white.mean(axis=0) > 0.40)[0]
    ys_w = np.where(pure_white.mean(axis=1) > 0.40)[0]
    if len(xs_w) < 100 or len(ys_w) < 100:
        px0, px1, py0, py1 = int(w * 0.02), int(w * 0.98), int(h * 0.04), int(h * 0.95)
    else:
        px0 = min(w - 10, int(xs_w[0]) + 8)
        px1 = max(px0 + 10, int(xs_w[-1]) - 8)
        py0 = min(h - 10, int(ys_w[0]) + 8)
        py1 = max(py0 + 10, int(ys_w[-1]) - 8)

    sheet = gray[py0:py1, px0:px1]
    sh, sw = sheet.shape
    if sh < 120 or sw < 200:
        return []

    # 2. 3px dilation so thin 1px or slightly skewed lines read cleanly
    dark = sheet < 185
    h_sm = np.maximum.reduce([dark[:-2], dark[1:-1], dark[2:]])
    v_sm = np.maximum.reduce([dark[:, :-2], dark[:, 1:-1], dark[:, 2:]])

    # Find horizontal lines spanning >= 35% of the white sheet width
    cand_h = _cluster_indices(np.where(h_sm.mean(axis=1) > 0.35)[0], max_gap=5)
    if len(cand_h) < 3:
        return []

    # Drop isolated top PDF toolbar line (e.g. y~42 separated by > 60px from the actual table)
    while len(cand_h) >= 3 and (cand_h[1] - cand_h[0]) > max(70, int(sh * 0.07)):
        cand_h.pop(0)
    # Drop isolated bottom border line if far below table
    while len(cand_h) >= 3 and (cand_h[-1] - cand_h[-2]) > max(90, int(sh * 0.09)):
        cand_h.pop()

    if len(cand_h) < 3:
        return []

    yt, yb = cand_h[0], cand_h[-1]
    if yb - yt < 50:
        return []

    # 3. Inside [yt..yb], find vertical border lines (spanning >= 62% of table height)
    v_band = v_sm[yt : yb + 1, :]
    v_raw = _cluster_indices(np.where(v_band.mean(axis=0) > 0.62)[0], max_gap=6)
    if len(v_raw) < 4:
        return []

    # Keep only vertical lines that actually touch horizontal lines (drop viewer page edges)
    v_valid: list[int] = []
    for vx in v_raw:
        # Check horizontal coverage just left or right of vx inside [yt..yb]
        right_slice = h_sm[yt : yb + 1, min(sw - 1, vx + 4) : min(sw, vx + 30)]
        left_slice = h_sm[yt : yb + 1, max(0, vx - 30) : max(1, vx - 4)]
        r_hits = int((right_slice.mean(axis=1) > 0.70).sum()) if right_slice.size else 0
        l_hits = int((left_slice.mean(axis=1) > 0.70).sum()) if left_slice.size else 0
        if max(r_hits, l_hits) >= 2:
            v_valid.append(vx)

    if len(v_valid) < 4:
        return []

    # 4. Split vertical lines into side-by-side table blocks where no horizontal lines bridge the gap
    blocks_v: list[list[int]] = [[v_valid[0]]]
    for vx in v_valid[1:]:
        prev_x = blocks_v[-1][-1]
        if vx - prev_x < 22:
            # Too narrow to be a real column — skip double border
            continue
        gap_slice = h_sm[yt : yb + 1, prev_x + 5 : vx - 5]
        bridged = int((gap_slice.mean(axis=1) > 0.75).sum()) if gap_slice.size else 0
        if bridged < 2:
            blocks_v.append([vx])
        else:
            blocks_v[-1].append(vx)

    blocks: list[dict[str, Any]] = []
    for v_rel in blocks_v:
        if len(v_rel) < 4:
            continue
        x0, x1 = v_rel[0], v_rel[-1]
        block_h = h_sm[yt : yb + 1, x0 : x1 + 1]
        y_local = _cluster_indices(np.where(block_h.mean(axis=1) > 0.72)[0], max_gap=4)
        # Filter out tiny sliver rows (< 10px)
        y_clean: list[int] = []
        for yv in y_local:
            if not y_clean or (yv - y_clean[-1]) >= 10:
                y_clean.append(yv)
        if len(y_clean) < 3:
            continue
        blocks.append(
            {
                "x_lines": [x + px0 for x in v_rel],
                "y_lines": [y + yt + py0 for y in y_clean],
            }
        )

    blocks.sort(key=lambda b: b["x_lines"][0])
    return blocks


def _extract_header_date_week(text: str) -> tuple[str | None, int | None]:
    date_iso = None
    week_num = None

    m_d = re.search(r"(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(20\d{2})", text)
    if m_d:
        try:
            date_iso = date(int(m_d.group(3)), int(m_d.group(2)), int(m_d.group(1))).isoformat()
        except ValueError:
            date_iso = None

    m_w = re.search(r"\(?\s*([12])\s*недел", text, re.IGNORECASE)
    if m_w:
        week_num = int(m_w.group(1))

    return date_iso, week_num


def _clean_room_text(raw: str) -> str | None:
    s = raw.replace("\n", " ").strip()
    s = re.sub(r"\s+", " ", s)
    # Strip stray border/dash punctuation from edges (fixes "145 -", ">", "|", etc.)
    s = s.strip("|-–—_.,:;<>[]()~=+*«»'\"\\ /")
    if not s:
        return None

    low = s.lower()
    # Keep known Russian word statuses verbatim
    if "д/о" in low or "д/0" in low or "д / о" in low:
        return "Д/О"
    if any(word in low for word in ("практ", "зал", "дист", "огта", "библ", "акт")):
        return s

    # For numeric room numbers (like "336-2, 330" or "128"), fix Cyrillic lookalikes from rus OCR
    if re.search(r"\d", s):
        s = s.translate(str.maketrans("зЗоОбБ", "330066"))
        # Dot between room numbers (e.g. "336-2.330") is almost always a comma
        s = re.sub(r"(?<=\d)\.(?=\d{2,3}\b)", ", ", s)
        # Keep only valid room characters: digits, hyphen, comma, slash, space, Cyrillic/Latin suffix letter
        s = re.sub(r"[^0-9А-Яа-яA-Za-z,\-/ ]+", "", s)
        s = re.sub(r"\s+", " ", s).strip("|-–—_,/ ")

    s = s.replace(" ,", ",").replace(", ", ",")
    s = re.sub(r",(?=\S)", ", ", s)

    # Real college room numbers always have at least 2 consecutive digits (e.g. 128, 336-2, 330)
    # Reject single punctuation/noise like ">", "-", "1", "l" so empty cells never spawn phantom classes!
    if not re.search(r"\d{2,}", s):
        return None

    return s or None


def _parse_rooms_image(img: Image.Image, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    w, h = img.size
    min_table_y = min(b["y_lines"][0] for b in blocks)
    header_box = (int(w * 0.12), max(0, int(min_table_y - h * 0.13)), int(w * 0.88), min_table_y)
    header_img = _prep_cell(img, header_box, scale=2, pad_in=0)

    matched_block = None
    matched_row = None

    if _has_tesseract():
        # Fast Linux/Docker path: 1 call for header + 1 call per table column strip (~3 spawns total!)
        header_txt = _ocr_single_tesseract(header_img, psm=6)
        date_iso, week_num = _extract_header_date_week(header_txt)

        for block in blocks:
            xs = block["x_lines"]
            ys = block["y_lines"]
            if len(xs) < 7 or len(ys) < 3:
                continue
            col_map = _ocr_column_strip_tesseract(img, xs[0], xs[1], ys, row_start=1)
            for r, txt in col_map.items():
                if GROUP_REGEX.search(txt):
                    matched_block = block
                    matched_row = r
                    logger.info("Tesseract strip matched group row %r -> %s", txt, GROUP_NAME)
                    break
            if matched_block is not None:
                break
    else:
        # Windows native batch OCR path (all crops processed in 1 PowerShell call)
        group_cells: list[tuple[dict[str, Any], int, Image.Image]] = []
        for block in blocks:
            xs = block["x_lines"]
            ys = block["y_lines"]
            if len(xs) < 7:
                continue
            for r in range(1, len(ys) - 1):
                if ys[r + 1] - ys[r] < 10:
                    continue
                box = (xs[0], ys[r], xs[1], ys[r + 1])
                if not _is_dash_or_empty(img, box):
                    group_cells.append((block, r, _prep_cell(img, box, scale=3, pad_in=2)))

        batch_imgs = [header_img] + [c[2] for c in group_cells]
        texts = ocr_images_batch(batch_imgs, psm=7)

        header_txt = texts[0]
        date_iso, week_num = _extract_header_date_week(header_txt)

        for idx, txt in enumerate(texts[1:]):
            cleaned = txt.replace("\n", " ").strip()
            if GROUP_REGEX.search(cleaned):
                matched_block, matched_row, _ = group_cells[idx]
                logger.info("OCR matched group row %r -> %s", cleaned, GROUP_NAME)
                break

    rooms: dict[str, str | None] = {str(p): None for p in range(1, 7)}
    if matched_block is not None and matched_row is not None:
        xs = matched_block["x_lines"]
        ys = matched_block["y_lines"]
        y1, y2 = ys[matched_row], ys[matched_row + 1]
        non_empty_pairs: list[tuple[int, Image.Image]] = []
        max_cols = min(6, len(xs) - 2)
        for p in range(1, max_cols + 1):
            box = (xs[p], y1, xs[p + 1], y2)
            if not _is_dash_or_empty(img, box):
                non_empty_pairs.append((p, _prep_cell(img, box, scale=3, pad_in=2)))

        if non_empty_pairs:
            room_texts = ocr_images_batch([im for _, im in non_empty_pairs], psm=7)
            for (p, _), rtxt in zip(non_empty_pairs, room_texts):
                rooms[str(p)] = _clean_room_text(rtxt)

    return {
        "kind": "rooms",
        "date_iso": date_iso,
        "week_number": week_num,
        "rooms": rooms,
        "matched_group": matched_block is not None,
    }


def _parse_substitutions_image(img: Image.Image, block: dict[str, Any]) -> dict[str, Any]:
    xs = block["x_lines"]
    ys = block["y_lines"]

    date_iso = None
    week_num = None
    real_rows = 0
    matched_rows: list[int] = []

    if _has_tesseract():
        # Fast Linux/Docker path: 1 call for top header band + 1 call for 'гр.' column strip!
        hdr_bot = ys[min(4, len(ys) - 1)]
        hdr_img = _prep_cell(img, (xs[0], ys[0], xs[-1], hdr_bot), scale=2, pad_in=2)
        date_iso, week_num = _extract_header_date_week(_ocr_single_tesseract(hdr_img, psm=6))

        if len(ys) > 3:
            col_map = _ocr_column_strip_tesseract(img, xs[1], xs[2], ys, row_start=2)
            for r, cleaned in col_map.items():
                if re.search(r"\d", cleaned) and not re.search(r"20\d{2}", cleaned):
                    real_rows += 1
                if GROUP_REGEX.search(cleaned):
                    matched_rows.append(r)
    else:
        header_candidates: list[Image.Image] = []
        for r in range(min(4, len(ys) - 1)):
            if ys[r + 1] - ys[r] >= 12:
                header_candidates.append(_prep_cell(img, (xs[0], ys[r], xs[-1], ys[r + 1]), scale=2, pad_in=2))

        data_rows: list[int] = []
        grp_imgs: list[Image.Image] = []
        for r in range(2, len(ys) - 1):
            if ys[r + 1] - ys[r] < 12:
                continue
            grp_box = (xs[1], ys[r], xs[2], ys[r + 1])
            if not _is_dash_or_empty(img, grp_box):
                data_rows.append(r)
                grp_imgs.append(_prep_cell(img, grp_box, scale=3, pad_in=2))

        batch_texts = ocr_images_batch(header_candidates + grp_imgs, psm=7)
        for htxt in batch_texts[: len(header_candidates)]:
            d_iso, wk = _extract_header_date_week(htxt)
            if d_iso and not date_iso:
                date_iso = d_iso
            if wk and not week_num:
                week_num = wk

        grp_texts = batch_texts[len(header_candidates) :]
        for r, gtxt in zip(data_rows, grp_texts):
            cleaned = gtxt.replace("\n", " ").strip()
            if re.search(r"\d", cleaned) and not re.search(r"20\d{2}", cleaned):
                real_rows += 1
            if GROUP_REGEX.search(cleaned):
                matched_rows.append(r)

    substitutions: list[dict[str, Any]] = []
    for r in matched_rows:
        y1, y2 = ys[r], ys[r + 1]
        # Columns: 0=№, 1=гр., 2=orig_pair, 3=orig_subj, 4=orig_teacher, 5=new_pair, 6=new_subj, 7=new_teacher, 8=room
        cell_imgs: list[tuple[int, Image.Image]] = []
        for c in range(2, min(9, len(xs) - 1)):
            box = (xs[c], y1, xs[c + 1], y2)
            if not _is_dash_or_empty(img, box):
                cell_imgs.append((c, _prep_cell(img, box, scale=3, pad_in=2)))

        vals: dict[int, str] = {}
        if cell_imgs:
            ctexts = ocr_images_batch([im for _, im in cell_imgs], psm=6)
            for (c, _), ctxt in zip(cell_imgs, ctexts):
                vals[c] = re.sub(r"\s+", " ", ctxt).strip()

        new_subj = vals.get(6, "")
        room = _clean_room_text(vals.get(8, ""))
        upper = new_subj.upper()
        if any(w in upper for w in ("СНЯТЬ", "ОТМЕН")):
            action = "cancel"
        elif room and "Д/О" in room.upper():
            action = "remote"
        elif "НАЗНАЧ" in upper or not new_subj:
            action = "assign"
        else:
            action = "replace"

        substitutions.append(
            {
                "orig_pair": vals.get(2, ""),
                "orig_subject": vals.get(3, ""),
                "orig_teacher": vals.get(4, ""),
                "new_pair": vals.get(5, "") or vals.get(2, ""),
                "new_subject": new_subj,
                "new_teacher": vals.get(7, ""),
                "room": room,
                "action": action,
                "note": "",
            }
        )

    return {
        "kind": "substitutions",
        "date_iso": date_iso,
        "week_number": week_num,
        "substitutions": substitutions,
        "all_substitutions_count": real_rows,
    }


def _parse_single_oriented_image(img: Image.Image) -> dict[str, Any] | None:
    """Attempt table detection and OCR at the image's current orientation."""
    gray = np.asarray(img.convert("L"))
    blocks = _find_table_blocks(gray)
    if not blocks:
        return None

    # Substitutions sheet: single wide table with >= 9 columns (10 vertical lines)
    if len(blocks) == 1 and len(blocks[0]["x_lines"]) >= 9:
        sub_res = _parse_substitutions_image(img, blocks[0])
        if sub_res["date_iso"] or sub_res["all_substitutions_count"] > 0 or sub_res["substitutions"]:
            return sub_res
        return None

    # Rooms sheet: 1 or 2 tables with 7 columns (8 vertical lines each)
    room_res = _parse_rooms_image(img, blocks)
    if room_res["matched_group"] or room_res["date_iso"]:
        return room_res
    return None


def _parse_image_auto_rotate(raw_bytes: bytes) -> dict[str, Any] | None:
    """
    Auto-detect sheet orientation (0°, 90°, 270°, 180°).
    If the college uploads a portrait scan (height > width, rotated 90° CW like 1588x2246),
    try 90° CCW (ROTATE_90) and 270° (ROTATE_270) first!
    """
    base_img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    w, h = base_img.size

    if h > w:
        # Portrait image -> landscape table rotated 90° CW (fix via ROTATE_90) or CCW (ROTATE_270)
        angles = [90, 270, 0, 180]
    else:
        angles = [0, 180, 90, 270]

    for angle in angles:
        if angle == 0:
            candidate = base_img
        elif angle == 90:
            candidate = base_img.transpose(Image.Transpose.ROTATE_90)
        elif angle == 180:
            candidate = base_img.transpose(Image.Transpose.ROTATE_180)
        else:
            candidate = base_img.transpose(Image.Transpose.ROTATE_270)

        parsed = _parse_single_oriented_image(candidate)
        if parsed is not None:
            if angle != 0:
                logger.info("Auto-rotated schedule image by %d° (%dx%d)", angle, w, h)
            return parsed

    return None


def parse_schedule_images_locally(images: list[tuple[bytes, str]]) -> dict[str, Any]:
    """
    Zero-API-key parser for МИС, ЛиДС schedule photos (1/2 rooms + 2/2 substitutions).
    Supports rotated portrait scans (90°/270°/180°) automatically!
    """
    result: dict[str, Any] = {
        "is_schedule_post": False,
        "date_iso": None,
        "week_number": None,
        "rooms": {},
        "substitutions": [],
        "all_substitutions_count": 0,
    }

    for raw_bytes, _mime in images:
        parsed = _parse_image_auto_rotate(raw_bytes)
        if not parsed:
            continue

        if parsed["kind"] == "substitutions":
            result["is_schedule_post"] = True
            if parsed["date_iso"] and not result["date_iso"]:
                result["date_iso"] = parsed["date_iso"]
            if parsed["week_number"] and not result["week_number"]:
                result["week_number"] = parsed["week_number"]
            result["substitutions"].extend(parsed["substitutions"])
            result["all_substitutions_count"] = max(
                result["all_substitutions_count"], parsed["all_substitutions_count"]
            )
        else:
            result["is_schedule_post"] = True
            if parsed["date_iso"]:
                result["date_iso"] = parsed["date_iso"]
            if parsed["week_number"]:
                result["week_number"] = parsed["week_number"]
            if parsed["matched_group"]:
                result["rooms"] = parsed["rooms"]

    return result
