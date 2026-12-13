import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.wsgi import application  # noqa: E402

app = application  # Vercel looks for a variable named `app`