"""Independent QA Diamond HTTP service."""
import logging

from waitress import serve

from qa_diamond import create_app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app = create_app()
    serve(app, host=app.config["BACKEND_HOST"], port=app.config["BACKEND_PORT"], threads=8)
