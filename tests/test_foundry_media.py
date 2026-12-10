"""Offline tests for the optional Foundry media skill."""
import base64
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import zlib

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('foundry_media', ROOT / 'skills/foundry-media/generate.py')
media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(media)
def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


PNG = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
       + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00')) + chunk(b'IEND', b''))
URL = 'https://example.services.ai.azure.com/providers/blackforestlabs/v1/flux-2-pro'


class Response:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, size):
        return self.value[:size]


class FoundryMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'flux2pro.url').write_text(URL)
        (self.root / 'flux2pro.key').write_text('test-key')
        self.prompt = self.root / 'prompt.txt'
        self.prompt.write_text('A small original robot.', encoding='utf-8')
        self.output = self.root / 'art.png'

    def test_request_and_response(self):
        class Opener:
            def open(inner, request, timeout):
                self.assertEqual(request.full_url, URL + '?api-version=preview')
                self.assertEqual(request.get_header('Authorization'), 'Bearer test-key')
                payload = json.loads(request.data)
                self.assertEqual(payload['num_images'], 1)
                self.assertEqual(payload['prompt'], 'A small original robot.')
                self.assertEqual(base64.b64decode(payload['input_image']), PNG)
                return Response(json.dumps({'data': [{'b64_json': base64.b64encode(PNG).decode()}]}).encode())
        reference = self.root / 'reference.png'
        reference.write_bytes(PNG)
        with patch.object(media, 'build_opener', return_value=Opener()):
            media.generate(self.root, self.prompt, self.output, 'my-deployment', [reference])
        self.assertEqual(self.output.read_bytes(), PNG)
        pixel_spec = importlib.util.spec_from_file_location('press_pixels', ROOT / 'skills/novel-to-comics/press_pixels.py')
        pixels = importlib.util.module_from_spec(pixel_spec)
        pixel_spec.loader.exec_module(pixels)
        self.assertEqual(pixels.png_dimensions(self.output.read_bytes()), (1, 1))

    def test_invalid_endpoint_and_existing_output_do_not_call_provider(self):
        with patch.object(media, 'build_opener') as opener:
            (self.root / 'flux2pro.url').write_text('https://evil.example' + media.PATH)
            with self.assertRaises(ValueError):
                media.generate(self.root, self.prompt, self.output, 'FLUX.2-pro', [])
            self.output.write_bytes(b'old')
            with self.assertRaises(ValueError):
                media.generate(self.root, self.prompt, self.output, 'FLUX.2-pro', [])
            opener.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b'old')

    def test_bad_response_and_http_error_do_not_create_output(self):
        class Opener:
            def open(inner, request, timeout):
                return Response(b'{"data":[{"b64_json":"bad"}]}')
        with patch.object(media, 'build_opener', return_value=Opener()):
            with self.assertRaises(ValueError):
                media.generate(self.root, self.prompt, self.output, 'FLUX.2-pro', [])
        self.assertFalse(self.output.exists())
        class Failure:
            def open(inner, request, timeout):
                raise HTTPError(request.full_url, 429, 'key secret', {}, None)
        with patch.object(media, 'build_opener', return_value=Failure()):
            with self.assertRaisesRegex(ValueError, '429') as error:
                media.generate(self.root, self.prompt, self.output, 'FLUX.2-pro', [])
        self.assertNotIn('secret', str(error.exception))
        self.assertFalse(self.output.exists())

    def test_consent_references_and_url_validation(self):
        with self.assertRaises(SystemExit):
            media.main(['--prompt-file', str(self.prompt), '--output', str(self.output)])
        self.assertEqual(media.endpoint_url(URL + '?api-version=preview'), URL + '?api-version=preview')
        for invalid in [URL + '?api-version=other', URL + '?key=secret', URL.replace('https:', 'http:'),
                        URL.replace('example.services.ai.azure.com', 'example.services.ai.azure.com.evil.test')]:
            with self.assertRaises(ValueError):
                media.endpoint_url(invalid)
        with self.assertRaises(ValueError):
            media.make_payload('prompt', 'model', [self.prompt] * 9)


if __name__ == '__main__':
    unittest.main()
