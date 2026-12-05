import io
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import app
import stl_uploads

ASCII = b'''solid test
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1 0 0
vertex 0 1 0
endloop
endfacet
endsolid test
'''
BINARY = b'\x00' * 80 + struct.pack('<I12fH', 1, *([0.] * 12), 0)
HEADERS = {'X-Staging-Request': '1'}


class StagingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        app.config.update(TESTING=True, STL_UPLOAD_DIR=self.directory.name)
        self.client = app.test_client()
        self.printer = patch('app._req', side_effect=AssertionError('Printer must not be contacted'))
        self.printer.start()

    def tearDown(self):
        self.printer.stop()
        self.directory.cleanup()

    def upload(self, content=ASCII, name='triangle.stl', headers=None):
        return self.client.post('/api/stl', data={'file': (io.BytesIO(content), name)}, headers=HEADERS if headers is None else headers)

    def test_ascii_roundtrip_delete(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201)
        file = response.json['file']
        self.assertEqual(file['size'], len(ASCII))
        self.assertTrue(file['uploaded_at'].endswith('+00:00'))
        self.assertEqual(self.client.get('/api/stl').json['files'][0]['id'], file['id'])
        url = '/api/stl/' + file['id']
        downloaded = self.client.get(url)
        self.assertEqual(downloaded.data, ASCII)
        self.assertIn('attachment;', downloaded.headers['Content-Disposition'])
        downloaded.close()
        self.assertEqual(self.client.delete(url, headers=HEADERS).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_binary_and_real_model(self):
        self.assertEqual(self.upload(BINARY, 'mesh.STL').status_code, 201)
        model = Path('/workspace/base.stl')
        if model.exists(): self.assertEqual(self.upload(model.read_bytes(), 'base.stl').status_code, 201)

    def test_names_and_duplicates(self):
        first = self.upload(name='../../<script>bad name.STL').json['file']
        second = self.upload(name='../../<script>bad name.STL').json['file']
        self.assertEqual(first['name'], 'scriptbad_name.stl')
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(len(list(Path(self.directory.name).iterdir())), 2)

    def test_invalid_models(self):
        for data, name in [(b'', 'empty.stl'), (b'G28\nM104 S220', 'gcode.stl'), (ASCII, 'mesh.gcode'), (BINARY[:-1], 'broken.stl'), (b'solid x\nendsolid x', 'empty.stl'), (ASCII.replace(b'vertex 0 1 0', b'vertex 0 1 1e999'), 'inf.stl')]:
            with self.subTest(name=name, data=data): self.assertEqual(self.upload(data, name).status_code, 400)
        self.assertEqual(list(Path(self.directory.name).iterdir()), [])

    def test_cross_site_and_missing_file(self):
        self.assertEqual(self.upload(headers={}).status_code, 403)
        self.assertEqual(self.upload(headers={**HEADERS, 'Origin': 'https://evil.example'}).status_code, 403)
        self.assertEqual(self.client.post('/api/stl', headers=HEADERS).status_code, 400)
        self.assertEqual(self.upload(headers={**HEADERS, 'Origin': 'http://localhost'}).status_code, 201)

    def test_limits_cleanup(self):
        with patch.object(stl_uploads, 'MAX_FILE_SIZE', 100):
            self.assertEqual(self.upload().status_code, 413)
            self.assertEqual(self.upload(b'x' * (1024 * 1024 + 1024)).status_code, 413)
        with patch.object(stl_uploads, 'MAX_STORAGE', 100):
            self.assertEqual(self.upload().status_code, 507)
        self.assertEqual(list(Path(self.directory.name).iterdir()), [])

    def test_symlink_refused(self):
        name = 'a' * 32 + '--triangle.stl'
        (Path(self.directory.name) / name).symlink_to('/etc/hosts')
        self.assertEqual(self.client.get('/api/stl/' + name).status_code, 404)
        self.assertEqual(self.client.delete('/api/stl/' + name, headers=HEADERS).status_code, 404)
        self.assertEqual(self.client.get('/api/stl').json['files'], [])

    def test_stl_never_sent_to_printer(self):
        response = self.client.post('/api/upload', data={'file': (io.BytesIO(ASCII), 'mesh.stl'), 'start': '1'})
        self.assertEqual(response.status_code, 400)

    def test_existing_page_and_cached_status(self):
        self.assertEqual(self.client.get('/api/status').status_code, 200)
        page = self.client.get('/')
        self.assertIn(b'id="stl-drop"', page.data)
        self.assertIn(b'Upload &amp; start', page.data)
        page.close()

if __name__ == '__main__': unittest.main()
