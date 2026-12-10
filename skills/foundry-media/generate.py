#!/usr/bin/env python3
"""Generate one approved FLUX.2 Pro image without logging credentials or prompts."""
import argparse
import base64
import binascii
import json
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PATH = '/providers/blackforestlabs/v1/flux-2-pro'
MAX_RESPONSE = 32 * 1024 * 1024
MAX_REFERENCE = 10 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def endpoint_url(value):
    try:
        url = urlsplit(value.strip())
        host = (url.hostname or '').lower()
        port = url.port
    except ValueError:
        raise ValueError('Expected an HTTPS Azure FLUX.2 Pro provider endpoint.') from None
    suffixes = ('.services.ai.azure.com', '.api.cognitive.microsoft.com')
    if (url.scheme != 'https' or not any(host.endswith(s) and len(host) > len(s) for s in suffixes)
            or url.username or url.password or port not in (None, 443)
            or url.path.rstrip('/') != PATH or url.fragment):
        raise ValueError('Expected an HTTPS Azure FLUX.2 Pro provider endpoint.')
    query = parse_qs(url.query, keep_blank_values=True)
    if query and query != {'api-version': ['preview']}:
        raise ValueError('Only api-version=preview is supported in the endpoint URL.')
    return urlunsplit(('https', url.netloc, PATH, urlencode({'api-version': 'preview'}), ''))


def make_payload(prompt, model, references):
    if not prompt.strip() or not model.strip():
        raise ValueError('Prompt and deployment name must not be empty.')
    if len(references) > 8:
        raise ValueError('FLUX.2 Pro supports at most eight reference images.')
    payload = {'model': model, 'prompt': prompt, 'width': 1024, 'height': 1024,
               'output_format': 'png', 'num_images': 1}
    for i, path in enumerate(references):
        data = path.read_bytes()
        if len(data) > MAX_REFERENCE or not (data.startswith(b'\x89PNG\r\n\x1a\n') or data.startswith(b'\xff\xd8\xff')):
            raise ValueError('References must be PNG or JPEG files of at most 10 MiB.')
        payload['input_image' if i == 0 else 'input_image_' + str(i + 1)] = base64.b64encode(data).decode('ascii')
    return payload


def generate(config_dir, prompt_file, output, model, references, timeout=290):
    if output.exists():
        raise ValueError('Output already exists; choose a new file.')
    if output.suffix.lower() != '.png':
        raise ValueError('Output must have a .png extension.')
    prompt = prompt_file.read_text(encoding='utf-8')
    payload = make_payload(prompt, model, references)
    endpoint = endpoint_url((config_dir / 'flux2pro.url').read_text(encoding='utf-8'))
    key = (config_dir / 'flux2pro.key').read_text(encoding='utf-8').strip()
    if not key or '\n' in key or '\r' in key:
        raise ValueError('Invalid Foundry key file.')
    request = Request(endpoint, data=json.dumps(payload).encode('utf-8'),
                      headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key}, method='POST')
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        raise ValueError('Foundry request failed with HTTP status ' + str(exc.code) + '; no automatic retry.') from None
    except (URLError, TimeoutError, OSError):
        raise ValueError('Foundry request failed or timed out; it may still have incurred a charge.') from None
    if len(body) > MAX_RESPONSE:
        raise ValueError('Foundry response exceeded the size limit.')
    try:
        result = json.loads(body)
        image = base64.b64decode(result['data'][0]['b64_json'], validate=True)
    except (ValueError, KeyError, IndexError, TypeError, binascii.Error):
        raise ValueError('Foundry returned an unsupported image response; no automatic retry.') from None
    if not image.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Foundry returned data that is not a PNG image.')
    with output.open('xb') as file:
        file.write(image)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prompt-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--config-dir', type=Path, default=Path.home() / '.secrets-foundry')
    parser.add_argument('--model', default='FLUX.2-pro', help='Foundry deployment name')
    parser.add_argument('--reference', type=Path, action='append', default=[])
    parser.add_argument('--timeout', type=int, default=290, help='Seconds to wait; the service gateway itself gives up near 300')
    parser.add_argument('--approved', action='store_true', help='Confirm the required prior user approval')
    args = parser.parse_args(argv)
    if not 30 <= args.timeout <= 600:
        parser.error('--timeout must be between 30 and 600 seconds.')
    if not args.approved:
        parser.error('Explicit approval is required before a paid request.')
    try:
        generate(args.config_dir, args.prompt_file, args.output, args.model, args.reference, args.timeout)
    except (OSError, ValueError) as exc:
        # OS exceptions may include private paths; do not print their details.
        print('Generation stopped: ' + (str(exc) if isinstance(exc, ValueError) else 'local file error.'), file=sys.stderr)
        return 1
    print('Image saved:', args.output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
