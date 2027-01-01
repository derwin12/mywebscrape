# app.py

from app import app

if __name__ == "__main__":
    print("Starting ....")
    try:
        from waitress import serve
    except ImportError:
        print("waitress is not installed, using the Flask development server")
        app.run(host="0.0.0.0", port=5000, debug=False)
    else:
        serve(app, host="0.0.0.0", port=5000)
