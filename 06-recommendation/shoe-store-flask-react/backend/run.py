import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    # Debug mode exposes the Werkzeug debugger; opt in with FLASK_DEBUG=1, never on a shared host.
    app.run(host='0.0.0.0', port=5000, debug=os.getenv('FLASK_DEBUG') == '1')
