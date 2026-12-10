"""
Smaller saved pages (rat-storage/compact.py, POST /compact, compact_storage.py): screenshots stored again as
JPEG quality 85 (they were quality 100: about four times the size), or removed for pages only classifiers use.
"""
import io
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from test_storage_service import TEST_API_KEY, _Base

_STORAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rat-storage')
sys.path.insert(0, _STORAGE)

# The real Pillow, also when another test registered a stub under "PIL" (test_lib_sources.py). Pillow loads parts
# of itself only when used, so the real modules are put in place for each test and the stubs restored afterwards.
def _swap_pil(modules):
    old = {k: v for k, v in sys.modules.items() if k == 'PIL' or k.startswith('PIL.')}
    for k in old:
        del sys.modules[k]
    sys.modules.update(modules)
    return old


_stubs = _swap_pil({})
try:
    from PIL import Image  # noqa: E402
    import PIL.ImageColor, PIL.ImageFile, PIL.JpegImagePlugin, PIL.PngImagePlugin  # noqa: E401,E402,F401
    from compact import MARK, compact_zip  # noqa: E402
finally:
    _REAL_PIL = _swap_pil(_stubs)


class _RealPil:
    def setUp(self):
        self._pil_before = _swap_pil(_REAL_PIL)
        super().setUp()

    def tearDown(self):
        super().tearDown()
        _swap_pil(self._pil_before)


HTML = b'<html><body>' + b'Katzenminze ' * 500 + b'</body></html>'


def _screenshot(fmt='JPEG'):
    """A page-like picture (text lines, some noise) saved as the backend did before: quality 100, 4:4:4."""
    rnd = random.Random(1)
    img = Image.new('RGB', (1280, 2400), 'white')
    px = img.load()
    for y in range(0, 2400, 24):
        for x in range(40, 1200):
            if rnd.random() < 0.35:
                for dy in range(10):
                    px[x, y + dy] = (rnd.randint(0, 60), rnd.randint(0, 60), rnd.randint(0, 120))
    out = io.BytesIO()
    img.save(out, format=fmt, **({'quality': 100, 'subsampling': 0} if fmt == 'JPEG' else {}))
    return out.getvalue()


def _page(folder, name='p.zip', shot='screenshot.jpg', fmt='JPEG'):
    path = os.path.join(folder, name)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('source.html', HTML)
        zf.writestr(shot, _screenshot(fmt))
    return path


class TestCompactZip(_RealPil, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()

    def test_screenshot_much_smaller_html_unchanged(self):
        path = _page(self.tmp)
        os.utime(path, (1_700_000_000, 1_700_000_000))
        before, after, what = compact_zip(path)
        self.assertEqual(what, 'compacted')
        self.assertLess(after, before * 0.6)
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(zf.read('source.html'), HTML)
            self.assertEqual(zf.comment, MARK)
            with Image.open(io.BytesIO(zf.read('screenshot.jpg'))) as img:
                self.assertEqual(img.size, (1280, 2400))
        self.assertEqual(int(os.path.getmtime(path)), 1_700_000_000)     # the date of the capture stays

    def test_compacted_once_never_again(self):
        path = _page(self.tmp)
        compact_zip(path)
        size = os.path.getsize(path)
        self.assertEqual(compact_zip(path)[2], 'unchanged')
        self.assertEqual(os.path.getsize(path), size)

    def test_png_becomes_jpeg(self):
        path = _page(self.tmp, shot='screenshot.png', fmt='PNG')
        compact_zip(path)
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(sorted(zf.namelist()), ['screenshot.jpg', 'source.html'])

    def test_strip_keeps_only_the_html(self):
        path = _page(self.tmp)
        compact_zip(path)                                                  # also after an earlier compaction
        self.assertEqual(compact_zip(path, strip_screenshot=True)[2], 'stripped')
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(zf.namelist(), ['source.html'])
            self.assertEqual(zf.read('source.html'), HTML)

    def test_pages_without_screenshot_and_pdfs_are_left_alone(self):
        path = os.path.join(self.tmp, 'pdf.zip')
        with zipfile.ZipFile(path, 'w') as zf:
            zf.writestr('source.html', b'pdf')
            zf.writestr('source.pdf', b'%PDF-1.4 ...')
        size = os.path.getsize(path)
        self.assertEqual(compact_zip(path)[2], 'unchanged')
        self.assertEqual(os.path.getsize(path), size)

    def test_a_broken_picture_is_kept(self):
        path = os.path.join(self.tmp, 'broken.zip')
        with zipfile.ZipFile(path, 'w') as zf:
            zf.writestr('source.html', HTML)
            zf.writestr('screenshot.jpg', b'not a picture')
        compact_zip(path)
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(zf.read('screenshot.jpg'), b'not a picture')


class TestEndpoint(_RealPil, _Base):
    def test_needs_the_key(self):
        self.assertEqual(self.client.post('/compact', json={'filenames': []}).status_code, 401)

    def test_compacts_and_strips(self):
        _page(self.tmpdir, 'a.zip')
        _page(self.tmpdir, 'b.zip')
        h = {'X-API-Key': TEST_API_KEY}
        r = self.client.post('/compact', json={'filenames': ['a.zip', 'gone.zip', '../x.zip']}, headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json['done'], r.json['missing']), (1, 2))       # '../x.zip' is x.zip in the folder
        self.assertGreater(r.json['saved_bytes'], 0)
        r = self.client.post('/compact', json={'filenames': ['b.zip'], 'strip_screenshot': True}, headers=h)
        with zipfile.ZipFile(os.path.join(self.tmpdir, 'b.zip')) as zf:
            self.assertEqual(zf.namelist(), ['source.html'])

    def test_at_most_200_per_request(self):
        r = self.client.post('/compact', json={'filenames': ['a.zip'] * 201}, headers={'X-API-Key': TEST_API_KEY})
        self.assertEqual(r.status_code, 400)


class TestCommandLine(_RealPil, unittest.TestCase):
    def test_estimate_changes_nothing_then_yes_compacts_all(self):
        tmp = tempfile.mkdtemp()
        try:
            paths = [_page(tmp, f'{i}.zip') for i in range(3)]
            sizes = [os.path.getsize(p) for p in paths]
            script = os.path.join(_STORAGE, 'compact_storage.py')
            out = subprocess.run([sys.executable, script, tmp], capture_output=True, text=True, check=True).stdout
            self.assertIn('Estimate from 3 pages', out)
            self.assertEqual([os.path.getsize(p) for p in paths], sizes)
            out = subprocess.run([sys.executable, script, tmp, '--yes', '--workers', '1'], capture_output=True,
                                 text=True, check=True).stdout
            self.assertIn('Done:', out)
            self.assertTrue(all(os.path.getsize(p) < s * 0.6 for p, s in zip(paths, sizes)))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
