# python scripts/build.py -> dist/cloud-conscience.zip (no terraform needed)
import pathlib
import zipfile

root = pathlib.Path(__file__).resolve().parent.parent
out = root / "dist" / "cloud-conscience.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted((root / "src").rglob("*.py")):
        z.write(p, p.relative_to(root / "src").as_posix())
print(f"built {out} ({out.stat().st_size} bytes)")
