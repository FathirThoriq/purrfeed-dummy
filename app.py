import os
from dotenv import load_dotenv
load_dotenv()

from purrfeed import create_app

app = create_app()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_ENV") == "development"
    app.run(host="0.0.0.0", port=5000, debug=debug_mode, threaded=True)