"""
Make all saved pages of a storage folder smaller: the screenshots are stored again as JPEG quality 85
(compact.py). RAT saved them with quality 100 until 2026-12-10: about four times the size, no visible difference.
In 25 saved pages: 5.2 MB -> 1.3 MB per screenshot.

    python compact_storage.py <storage folder>                 # estimate only (50 pages), changes nothing
    python compact_storage.py <storage folder> --yes           # all pages (runs again where it stopped)
    python compact_storage.py <storage folder> --yes --workers 4

Pages are rewritten one by one, each replaced only when the new file is complete; a page compacted once is
skipped. It can run while RAT runs (it reads and writes each page in under a second). Screenshots are not
removed here: which pages only classifiers use is decided by the frontend (STORAGE_STRIP_SCREENSHOTS_DAYS).
Needs Pillow (pip install pillow).
"""
import argparse
import os
import random
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compact import compact_zip  # noqa: E402


def _one(path):
    try:
        return compact_zip(path)
    except Exception as e:
        return 0, 0, f"failed: {e}"


def _estimate(paths, n=50):
    import tempfile
    sample = random.Random(1).sample(paths, min(n, len(paths)))
    before = after = 0
    with tempfile.TemporaryDirectory() as tmp:
        for p in sample:
            copy = os.path.join(tmp, os.path.basename(p))
            shutil.copy2(p, copy)
            b, a, _ = _one(copy)
            before, after = before + b, after + (a or b)
            os.remove(copy)
    return before, after, len(sample)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folder')
    parser.add_argument('--yes', action='store_true', help='compact all pages (without it: an estimate only)')
    parser.add_argument('--workers', type=int, default=2, help='pages compacted at the same time (default 2)')
    args = parser.parse_args()
    paths = [e.path for e in os.scandir(args.folder) if e.is_file() and e.name.endswith('.zip')]
    total = sum(os.path.getsize(p) for p in paths)
    print(f"{len(paths)} saved pages, {total / 2**30:.1f} GB")
    if not paths:
        return
    if not args.yes:
        before, after, n = _estimate(paths)
        share = after / before if before else 1
        print(f"Estimate from {n} pages (copies, nothing changed): {100 * share:.0f} % of the size, about "
              f"{total * share / 2**30:.1f} GB afterwards. Run again with --yes to compact them.")
        return
    started, done, saved, failed = time.time(), 0, 0, 0
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for before, after, what in pool.map(_one, paths, chunksize=20):
            done += 1
            if str(what).startswith('failed'):
                failed += 1
            else:
                saved += before - after
            if done % 500 == 0 or done == len(paths):
                rate = done / max(1, time.time() - started)
                print(f"{done}/{len(paths)} pages, {saved / 2**30:.1f} GB saved, {failed} failed, "
                      f"about {(len(paths) - done) / rate / 60:.0f} min left", flush=True)
    print(f"Done: {saved / 2**30:.1f} GB saved, {failed} page(s) could not be read (left as they were).")


if __name__ == '__main__':
    main()
