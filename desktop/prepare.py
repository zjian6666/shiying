"""Fetch pinned redistributables from their publishers and check archive digests."""
from __future__ import annotations

import shutil
import urllib.request
import zipfile

from package import CACHE, DEPS, HASHES, artifact


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in HASHES:
        if name.startswith('node-v'):
            url = 'https://nodejs.org/dist/v24.24.0/' + name
        elif name.startswith('python-'):
            url = 'https://www.python.org/ftp/python/3.14.11/' + name
        elif name == 'webview2.zip':
            url = 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.4443.33/microsoft.web.webview2.1.0.4443.33.nupkg'
        elif name == 'GPL-3.0.txt':
            url = 'https://www.gnu.org/licenses/gpl-3.0.txt'
        else:
            raise ValueError(name)
        path = CACHE / name
        if not path.exists():
            print('Downloading', name, flush=True)
            temporary = path.with_suffix('.downloading')
            with urllib.request.urlopen(url, timeout=100) as src, temporary.open('wb') as target:
                shutil.copyfileobj(src, target)
            temporary.replace(path)
        artifact(name)
        print('SHA-256 OK', name)
    with zipfile.ZipFile(artifact('webview2.zip')) as sdk:
        dest = DEPS / 'webview'
        for item in ('build/native/include/WebView2.h', 'build/native/x64/WebView2Loader.dll',
                     'LICENSE.txt', 'NOTICE.txt'):
            sdk.extract(item, dest)


if __name__ == '__main__':
    main()
