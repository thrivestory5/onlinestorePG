import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import BandengHandler
from db import DB_PATH, init_db

init_db(DB_PATH)


class handler(BandengHandler):
    pass
