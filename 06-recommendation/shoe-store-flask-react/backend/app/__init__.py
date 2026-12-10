import os

from flask import Flask, jsonify
from flask_cors import CORS
from app.routes.products import products_bp

def create_app():
    app = Flask(__name__)

    # Enable CORS for all routes and origins (during development)
    CORS(app)

    # Or to restrict to specific origin:
    # CORS(app, resources={r"/api/*": {"origins": "http://localhost:3000"}})

    app.register_blueprint(products_bp)

    @app.route('/api/health')
    def health():
        # Result of the last healthcheck.sh run, shown in the header.
        path = os.path.join(os.path.dirname(__file__), '..', '..', 'health.json')
        if not os.path.exists(path):
            return jsonify({"checked_at": None})
        with open(path) as f:
            return app.response_class(f.read(), mimetype='application/json')

    return app
