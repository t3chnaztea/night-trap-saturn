"""Exercise the local patcher page with both original discs in Chrome."""
import argparse
import asyncio
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import time

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]


async def run(manifest, media, chrome):
    dest = ROOT / 'build/qa'
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest, prefix='browser-') as tmp:
        folder = Path(tmp)
        site = folder/'site'
        shutil.copytree(ROOT/'docs', site)
        shutil.copyfile(manifest, site/'release.json')
        handler = lambda *args, **kwargs: SimpleHTTPRequestHandler(*args, directory=site, **kwargs)
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            async with async_playwright() as playwright:
                context = await playwright.chromium.launch_persistent_context(folder/'profile',
                    executable_path=chrome, downloads_path=folder/'downloads', headless=True,
                    args=['--disable-background-networking','--no-first-run'])
                try:
                    page = await context.new_page()
                    await page.goto(f'http://127.0.0.1:{server.server_port}/')
                    # Chrome's file chooser supplies actual directory-relative paths.
                    for number, path in enumerate(media, 1):
                        await page.locator(f'#disc{number}').set_input_files(path.resolve())
                    start = time.monotonic()
                    await page.get_by_role('button', name='Build Saturn discs', exact=True).click()
                    await page.wait_for_function("!document.querySelector('button').disabled",timeout=360000)
                    links = page.locator('#downloads a')
                    if await links.count() != 4:
                        raise ValueError(await page.locator('#status').inner_text())
                    spec = json.loads(manifest.read_text())
                    for i in range(4):
                        async with page.expect_download(timeout=120000) as event:
                            await links.nth(i).click()
                        download = await event.value
                        expected = spec['outputs'][i//2]['sha256'] if i%2 == 0 else hashlib.sha256(spec['cue'].encode('ascii')).hexdigest()
                        with (await download.path()).open('rb') as stream:
                            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                                raise ValueError('Downloaded file hash mismatch')
                    elapsed = time.monotonic()-start
                    await page.locator('#disc1').set_input_files(media[1].resolve())
                    await page.get_by_role('button', name='Build Saturn discs', exact=True).click()
                    await page.wait_for_function("!document.querySelector('button').disabled", timeout=90000)
                    if 'Expected Night Trap (USA) (Disc 1)' not in await page.locator('#status').inner_text() or await links.count():
                        raise ValueError('The browser offered a download for the wrong original')
                    print(f'PASS: Chrome patcher reproduced both BIN/CUE pairs in {elapsed:.1f} seconds')
                    print('PASS: Chrome patcher rejected an incorrect original before download')
                finally:
                    await context.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=ROOT/'docs/release.json')
    parser.add_argument('--chrome', type=Path)
    parser.add_argument('folders', type=Path, nargs=2)
    args = parser.parse_args()
    asyncio.run(run(args.manifest, args.folders, args.chrome))
