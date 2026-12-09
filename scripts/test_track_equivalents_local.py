"""Run local QA without application startup, dotenv, networking or real databases.

Usage: installed-python scripts/test_track_equivalents_local.py <pytest args>
Optional --site-packages PATH reuses installed local dependencies read-only.
"""
import os
from pathlib import Path
import socket
import sys
import types

root = Path(__file__).resolve().parents[1]
args = sys.argv[1:]
if args[:1] == ["--site-packages"]:
    sys.path.insert(0, args[1])
    args = args[2:]
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
import dotenv
dotenv.load_dotenv = lambda *a, **kw: False
# Import source modules without executing the application factory/configuration.
app = types.ModuleType("app")
app.__path__ = [str(root / "backend/app")]
sys.modules["app"] = app
from app.extensions import db
app.db = db
for package in ("warehouse", "routes"):
    module = types.ModuleType("app." + package)
    module.__path__ = [str(root / "backend/app" / package)]
    sys.modules["app." + package] = module
    setattr(app, package, module)

def forbidden_network(*args, **kwargs):
    raise RuntimeError("Network disabled in isolated Track QA")

socket.socket.connect = forbidden_network
socket.create_connection = forbidden_network
import pytest
raise SystemExit(pytest.main(["-p", "no:cacheprovider", *args]))
