"""Start the app:  python run.py   then open http://127.0.0.1:8000/docs"""
import uvicorn

from app import config

if __name__ == "__main__":
    if config.HOST != "127.0.0.1":
        print("WARNING: HOST is not 127.0.0.1 and this tool has NO login. "
              "Anyone who can reach this address can use it.")
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False)
