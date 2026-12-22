"""Map import names to the PyPI distribution that provides them.

Most packages install under the same name they import as. This table only lists the
exceptions, such as `cv2` (opencv-python) and `PIL` (Pillow).
"""

from __future__ import annotations

import sys

IMPORT_TO_DIST: dict[str, str] = {
    "cv2": "opencv-python",
    "PIL": "Pillow",
    "yaml": "PyYAML",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "serial": "pyserial",
    "usb": "pyusb",
    "OpenSSL": "pyOpenSSL",
    "Crypto": "pycryptodome",
    "Cryptodome": "pycryptodomex",
    "jwt": "PyJWT",
    "attr": "attrs",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "fitz": "PyMuPDF",
    "win32com": "pywin32",
    "win32api": "pywin32",
    "win32con": "pywin32",
    "win32gui": "pywin32",
    "pythoncom": "pywin32",
    "pywintypes": "pywin32",
    "magic": "python-magic",
    "git": "GitPython",
    "zmq": "pyzmq",
    "psycopg2": "psycopg2-binary",
    "MySQLdb": "mysqlclient",
    "ldap": "python-ldap",
    "markdown": "Markdown",
    "jinja2": "Jinja2",
    "flask_cors": "flask-cors",
    "googleapiclient": "google-api-python-client",
    "google.protobuf": "protobuf",
    "telegram": "python-telegram-bot",
    "discord": "discord.py",
    "socks": "PySocks",
    "wx": "wxPython",
    "gi": "PyGObject",
    "Xlib": "python-xlib",
    "pygments": "Pygments",
    "tomli_w": "tomli-w",
    "ruamel": "ruamel.yaml",
    "pkg_resources": "setuptools",
    "dns": "dnspython",
    "engineio": "python-engineio",
    "socketio": "python-socketio",
    "nacl": "PyNaCl",
    "cairo": "pycairo",
    "slugify": "python-slugify",
    "multipart": "python-multipart",
    "jose": "python-jose",
    "speech_recognition": "SpeechRecognition",
    "grpc": "grpcio",
}

# Namespace packages where the top-level name does not identify a distribution.
AMBIGUOUS_NAMESPACES = frozenset({"google"})


def is_stdlib(module: str) -> bool:
    return module.split(".")[0] in sys.stdlib_module_names


def dist_for(module: str) -> str | None:
    """Return the distribution for an imported module, or None when it is ambiguous."""
    parts = module.split(".")
    for size in (2, 1):
        key = ".".join(parts[:size])
        if key in IMPORT_TO_DIST:
            return IMPORT_TO_DIST[key]
    if parts[0] in AMBIGUOUS_NAMESPACES:
        return None
    return parts[0]
