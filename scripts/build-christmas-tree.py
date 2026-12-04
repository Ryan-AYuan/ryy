#!/usr/bin/env python3
"""Build interactive Christmas tree static site into code/.

Selects photos from photo/, patches upstream Vite app, builds, and syncs dist.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = Path("/tmp/christmas-tree-build")
OUT_DIR = ROOT / "code" / "interactive_christmas_tree_20261204"
PHOTO_ROOT = ROOT / "photo"
BASE_PATH = "/ryy/code/interactive_christmas_tree_20261204/"

TOP_PHOTO = PHOTO_ROOT / "moments_of_love" / "微信图片_20260908111956_26_33.jpg"
ALBUMS = ["moments_of_love", "forever&3k", "weekend", "food"]
BODY_COUNT = 23  # top + 23 body = 24 unique textures
MAX_ORIGINAL_BYTES = 2 * 1024 * 1024
MAX_EDGE = 1280
JPEG_QUALITY = 85
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def run(cmd: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(cwd) if cwd else None)


def list_album_photos(album: str) -> list[Path]:
    folder = PHOTO_ROOT / album
    files = [
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    ]
    return sorted(files, key=lambda p: p.name.lower())


def pick_balanced(exclude: set[Path], need: int) -> list[Path]:
    pools: dict[str, list[Path]] = {}
    for album in ALBUMS:
        pools[album] = [p for p in list_album_photos(album) if p.resolve() not in exclude]

    # Target roughly even counts, remainder goes to earlier albums.
    base = need // len(ALBUMS)
    rem = need % len(ALBUMS)
    quotas = {
        album: base + (1 if i < rem else 0)
        for i, album in enumerate(ALBUMS)
    }

    picks: list[Path] = []
    used: set[Path] = set()

    def take_even(files: list[Path], count: int) -> list[Path]:
        if count <= 0 or not files:
            return []
        if count >= len(files):
            return list(files)
        # Spread across the album instead of taking only the first files.
        chosen = []
        for i in range(count):
            idx = round(i * (len(files) - 1) / max(count - 1, 1)) if count > 1 else 0
            chosen.append(files[idx])
        # Dedup while preserving order if rounding collided.
        out = []
        seen = set()
        for p in chosen:
            if p in seen:
                continue
            seen.add(p)
            out.append(p)
        # Fill if dedup shortened the list.
        for p in files:
            if len(out) >= count:
                break
            if p not in seen:
                seen.add(p)
                out.append(p)
        return out[:count]

    for album in ALBUMS:
        selected = take_even(pools[album], quotas[album])
        for p in selected:
            if p in used:
                continue
            picks.append(p)
            used.add(p)

    if len(picks) < need:
        leftovers = []
        for album in ALBUMS:
            leftovers.extend(p for p in pools[album] if p not in used)
        leftovers.sort(key=lambda p: (p.stat().st_size, p.name.lower()))
        for p in leftovers:
            if len(picks) >= need:
                break
            picks.append(p)
            used.add(p)

    if len(picks) < need:
        raise SystemExit(f"Not enough photos: need {need}, got {len(picks)}")
    return picks[:need]


def save_photo(src: Path, dest: Path) -> tuple[str, int, int]:
    """Copy original, or protectively resize if too large. Returns mode, in_size, out_size."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    in_size = src.stat().st_size
    if in_size <= MAX_ORIGINAL_BYTES:
        # keep bytes as-is but normalize to .jpg filename expected by app
        if src.suffix.lower() in {".jpg", ".jpeg"}:
            shutil.copy2(src, dest)
            return "original", in_size, dest.stat().st_size
        # convert non-jpeg originals to jpeg without aggressive downscale
        im = Image.open(src)
        if im.mode in ("RGBA", "P"):
            im = im.convert("RGB")
        elif im.mode != "RGB":
            im = im.convert("RGB")
        im.save(dest, format="JPEG", quality=92, optimize=True)
        return "reencoded", in_size, dest.stat().st_size

    im = Image.open(src)
    if im.mode in ("RGBA", "P"):
        im = im.convert("RGB")
    elif im.mode != "RGB":
        im = im.convert("RGB")
    w, h = im.size
    scale = min(1.0, MAX_EDGE / max(w, h))
    if scale < 1.0:
        im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    im.save(dest, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return "resized", in_size, dest.stat().st_size


def patch_tsconfig() -> None:
    """Node 18 / older TypeScript may not understand erasableSyntaxOnly."""
    for path in BUILD_DIR.glob("tsconfig*.json"):
        text = path.read_text(encoding="utf-8")
        if "erasableSyntaxOnly" not in text:
            continue
        lines = [line for line in text.splitlines(True) if "erasableSyntaxOnly" not in line]
        path.write_text("".join(lines), encoding="utf-8")
        print(f"patched {path.name}: removed erasableSyntaxOnly")


def patch_upstream() -> None:
    patch_tsconfig()
    app = BUILD_DIR / "src" / "App.tsx"
    text = app.read_text(encoding="utf-8")
    old_photos = """// --- 动态生成照片列表 (top.jpg + 1.jpg 到 31.jpg) ---
const TOTAL_NUMBERED_PHOTOS = 31;
// 修改：将 top.jpg 加入到数组开头
const bodyPhotoPaths = [
  '/photos/top.jpg',
  ...Array.from({ length: TOTAL_NUMBERED_PHOTOS }, (_, i) => `/photos/${i + 1}.jpg`)
];"""
    new_photos = f"""// --- 动态生成照片列表 (top.jpg + 1.jpg 到 {BODY_COUNT}.jpg) ---
const TOTAL_NUMBERED_PHOTOS = {BODY_COUNT};
const photoUrl = (name: string) => `${{import.meta.env.BASE_URL}}photos/${{name}}`;
const bodyPhotoPaths = [
  photoUrl('top.jpg'),
  ...Array.from({{ length: TOTAL_NUMBERED_PHOTOS }}, (_, i) => photoUrl(`${{i + 1}}.jpg`))
];"""
    if old_photos not in text:
        raise SystemExit("Could not find photo path block in App.tsx")
    text = text.replace(old_photos, new_photos, 1)

    old_counts = """  counts: {
    foliage: 15000,
    ornaments: 300,   // 拍立得照片数量
    elements: 200,    // 圣诞元素数量
    lights: 400       // 彩灯数量
  },"""
    new_counts = """  counts: {
    foliage: 10000,
    ornaments: 200,   // 拍立得照片数量
    elements: 200,    // 圣诞元素数量
    lights: 400       // 彩灯数量
  },"""
    if old_counts not in text:
        raise SystemExit("Could not find CONFIG.counts block in App.tsx")
    text = text.replace(old_counts, new_counts, 1)

    old_stats = """
      {/* UI - Stats */}
      <div style={{ position: 'absolute', bottom: '30px', left: '40px', color: '#888', zIndex: 10, fontFamily: 'sans-serif', userSelect: 'none' }}>
        <div style={{ marginBottom: '15px' }}>
          <p style={{ fontSize: '10px', letterSpacing: '2px', textTransform: 'uppercase', marginBottom: '4px' }}>Memories</p>
          <p style={{ fontSize: '24px', color: '#FFD700', fontWeight: 'bold', margin: 0 }}>
            {CONFIG.counts.ornaments.toLocaleString()} <span style={{ fontSize: '10px', color: '#555', fontWeight: 'normal' }}>POLAROIDS</span>
          </p>
        </div>
        <div>
          <p style={{ fontSize: '10px', letterSpacing: '2px', textTransform: 'uppercase', marginBottom: '4px' }}>Foliage</p>
          <p style={{ fontSize: '24px', color: '#004225', fontWeight: 'bold', margin: 0 }}>
            {(CONFIG.counts.foliage / 1000).toFixed(0)}K <span style={{ fontSize: '10px', color: '#555', fontWeight: 'normal' }}>EMERALD NEEDLES</span>
          </p>
        </div>
      </div>
"""
    if old_stats not in text:
        raise SystemExit("Could not find UI Stats block in App.tsx")
    text = text.replace(old_stats, "\n", 1)
    app.write_text(text, encoding="utf-8")

    vite = BUILD_DIR / "vite.config.ts"
    vite.write_text(
        """import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  base: '%s',
})
"""
        % BASE_PATH,
        encoding="utf-8",
    )

    index = BUILD_DIR / "index.html"
    idx = index.read_text(encoding="utf-8")
    idx = idx.replace("<title>christmas-tree</title>", "<title>2026 Christmas Tree for Ryy</title>")
    index.write_text(idx, encoding="utf-8")


def prepare_photos() -> None:
    if not TOP_PHOTO.is_file():
        raise SystemExit(f"Missing top photo: {TOP_PHOTO}")
    photos_dir = BUILD_DIR / "public" / "photos"
    if photos_dir.exists():
        shutil.rmtree(photos_dir)
    photos_dir.mkdir(parents=True)

    exclude = {TOP_PHOTO.resolve()}
    body = pick_balanced(exclude, BODY_COUNT)

    manifest = []
    mode, inn, out = save_photo(TOP_PHOTO, photos_dir / "top.jpg")
    manifest.append(("top.jpg", str(TOP_PHOTO.relative_to(ROOT)), mode, inn, out))
    print(f"top <- {TOP_PHOTO.name} [{mode}] {inn/1024/1024:.2f}MB -> {out/1024/1024:.2f}MB")

    for i, src in enumerate(body, start=1):
        dest = photos_dir / f"{i}.jpg"
        mode, inn, out = save_photo(src, dest)
        manifest.append((dest.name, str(src.relative_to(ROOT)), mode, inn, out))
        print(f"{i:02d} <- {src} [{mode}] {inn/1024/1024:.2f}MB -> {out/1024/1024:.2f}MB")

    total = sum(x[4] for x in manifest)
    print(f"Selected {len(manifest)} photos, output total {total/1024/1024:.2f} MB")
    (BUILD_DIR / "photo-manifest.tsv").write_text(
        "dest\tsource\tmode\tin_bytes\tout_bytes\n"
        + "\n".join(f"{a}\t{b}\t{c}\t{d}\t{e}" for a, b, c, d, e in manifest)
        + "\n",
        encoding="utf-8",
    )


def ensure_upstream() -> None:
    # Always start from a clean upstream clone so patches apply reliably.
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "https://github.com/moleculemmeng020425/christmas-tree.git",
            str(BUILD_DIR),
        ]
    )


def build_and_sync() -> None:
    run(["npm", "ci"], cwd=BUILD_DIR)
    run(["npm", "run", "build"], cwd=BUILD_DIR)
    dist = BUILD_DIR / "dist"
    if not dist.is_dir():
        raise SystemExit("dist/ missing after build")
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    shutil.copytree(dist, OUT_DIR)
    print(f"Synced to {OUT_DIR}")
    print(f"Photo manifest: {BUILD_DIR / 'photo-manifest.tsv'}")


def main() -> int:
    ensure_upstream()
    prepare_photos()
    patch_upstream()
    build_and_sync()
    print("OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"Command failed: {exc}", file=sys.stderr)
        raise SystemExit(exc.returncode)
