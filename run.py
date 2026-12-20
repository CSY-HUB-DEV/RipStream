"""Start the app:  python run.py   then open http://127.0.0.1:8003"""
import uvicorn

from app import config

if __name__ == "__main__":
    if config.HOST != "127.0.0.1":
        print("WARNING: HOST is not 127.0.0.1 and this tool has NO login. "
              "Anyone who can reach this address can use it.")
    print(f"\nOpen the downloader in your browser:  http://{config.HOST}:{config.PORT}\n")
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False)