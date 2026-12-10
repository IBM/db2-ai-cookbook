import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    # Debug mode exposes the Werkzeug debugger; opt in with FLASK_DEBUG=1, never on a shared host.
    # Localhost only: the browser reaches this API through Vite's proxy, never directly.
    app.run(host='127.0.0.1', port=int(os.getenv('BACKEND_PORT', '5000')), debug=os.getenv('FLASK_DEBUG') == '1')
