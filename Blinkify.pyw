# Double-click this file to start Blinkify without a console window.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from blinkify.app import main  # noqa: E402

main()
